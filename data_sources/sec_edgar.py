"""SEC EDGAR client — free, no API key. Requires a descriptive User-Agent.

Docs: https://www.sec.gov/edgar/sec-api-documentation
"""
from __future__ import annotations

import time
from datetime import date

import requests

TICKERS_URL = "https://www.sec.gov/files/company_tickers_exchange.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"

# Each metric lists XBRL tags in priority order; companies tag the same idea differently.
METRICS = {
    "revenue": [
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "Revenues",
        "SalesRevenueNet",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
    ],
    "gross_profit": ["GrossProfit"],
    "operating_income": ["OperatingIncomeLoss"],
    "net_income": ["NetIncomeLoss", "ProfitLoss"],
    "eps_diluted": ["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted"],
    "operating_cash_flow": ["NetCashProvidedByUsedInOperatingActivities"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment"],
    "rnd": ["ResearchAndDevelopmentExpense"],
}


class SecEdgarClient:
    def __init__(self, user_agent: str, session: requests.Session | None = None):
        if not user_agent or "@" not in user_agent:
            raise ValueError("SEC requires a User-Agent with a contact email, e.g. 'EarningsLens you@school.edu'")
        self.s = session or requests.Session()
        self.s.headers.update({"User-Agent": user_agent, "Accept-Encoding": "gzip, deflate"})
        self._tickers = None

    def _get(self, url: str) -> dict:
        for attempt in range(3):
            r = self.s.get(url, timeout=30)
            if r.status_code == 200:
                return r.json()
            if r.status_code in (429, 503):
                time.sleep(1.5 * (attempt + 1))
                continue
            break
        raise RuntimeError(f"SEC EDGAR returned HTTP {r.status_code} for {url}")

    def lookup(self, ticker: str) -> dict:
        """Ticker -> {cik, name, ticker, exchange}."""
        if self._tickers is None:
            data = self._get(TICKERS_URL)
            fields = data["fields"]
            self._tickers = {row[fields.index("ticker")].upper(): dict(zip(fields, row)) for row in data["data"]}
        t = ticker.upper().strip().replace(".", "-")
        if t not in self._tickers:
            raise ValueError(f"Ticker '{ticker}' not found in SEC's company list")
        return self._tickers[t]

    def company_facts(self, cik: int) -> dict:
        return self._get(FACTS_URL.format(cik=int(cik)))


# ---------------------------------------------------------------------------
# Turning raw XBRL facts into a clean quarterly series
# ---------------------------------------------------------------------------
def _d(s: str) -> date:
    return date.fromisoformat(s)


def _days(a: str, b: str) -> int:
    return (_d(b) - _d(a)).days


def quarterly_series(facts: dict, tags: list[str]) -> tuple[str | None, dict[str, float]]:
    """Return (tag_used, {quarter_end_date: value}) for the first tag with data.

    10-Qs report some items (cash flow) year-to-date, and Q4 usually only appears
    inside the annual 10-K, so we derive missing quarters by differencing:
    Q = YTD(end) - YTD(previous quarter end) when both share the same start date.
    """
    usgaap = facts.get("facts", {}).get("us-gaap", {})
    found: list[tuple[str, dict[str, float]]] = []
    for tag in tags:
        if tag not in usgaap:
            continue
        units = usgaap[tag].get("units", {})
        unit_key = "USD" if "USD" in units else ("USD/shares" if "USD/shares" in units else next(iter(units), None))
        if not unit_key:
            continue
        # de-duplicate by (start, end), keeping the most recently filed value (restatements win)
        dur: dict[tuple[str, str], tuple[str, float]] = {}
        for f in units[unit_key]:
            if "start" not in f or "end" not in f:
                continue
            key = (f["start"], f["end"])
            if key not in dur or f.get("filed", "") > dur[key][0]:
                dur[key] = (f.get("filed", ""), float(f["val"]))
        out: dict[str, float] = {}
        for (start, end), (_, val) in dur.items():
            if 80 <= _days(start, end) <= 100:
                out[end] = val
        # Per-share values (EPS) are differenced too; because share counts move during the
        # year this is a close approximation for Q4, the standard workaround analysts use.
        for (start, end), (_, val) in dur.items():
            if end in out or _days(start, end) <= 100:
                continue
            for (s2, e2), (_, v2) in dur.items():
                if s2 == start and 80 <= _days(e2, end) <= 100:
                    out[end] = val - v2
                    break
        if out:
            found.append((tag, out))
    if not found:
        return None, {}
    # Companies switch tags over the years (e.g. NVIDIA moved from
    # RevenueFromContractWithCustomer... to Revenues around 2020). Use the tag with the
    # MOST RECENT data as primary, then backfill older quarters from the other tags.
    found.sort(key=lambda x: (max(x[1]), len(x[1])), reverse=True)
    primary_tag, merged = found[0][0], dict(found[0][1])
    for _, series in found[1:]:
        for end, val in series.items():
            merged.setdefault(end, val)
    return primary_tag, dict(sorted(merged.items()))


def find_period(series_ends: list[str], target_end: str | None, tolerance_days: int = 20) -> str | None:
    """Match a fiscal quarter end (from the transcript provider) to an EDGAR period end."""
    if not series_ends:
        return None
    if not target_end:
        return series_ends[-1]
    best = min(series_ends, key=lambda e: abs(_days(e, target_end)))
    return best if abs(_days(best, target_end)) <= tolerance_days else None


def offset_period(series_ends: list[str], anchor: str, days_back: int, tolerance: int = 25) -> str | None:
    cands = [e for e in series_ends if abs(_days(e, anchor) - days_back) <= tolerance]
    return cands[0] if cands else None
