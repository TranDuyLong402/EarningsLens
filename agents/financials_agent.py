"""Agent 2 — Financials Agent.

Deterministic (no LLM): pulls the company's XBRL facts from SEC EDGAR and builds a
clean quarterly table of reported numbers + derived margins. This is the "ground
truth" that the Fact-Check Agent holds management's statements up against.
"""
from __future__ import annotations

from data_sources.sec_edgar import METRICS, find_period, offset_period, quarterly_series

from .base import Agent

LABELS = {
    "revenue": "Revenue",
    "gross_profit": "Gross profit",
    "operating_income": "Operating income",
    "net_income": "Net income",
    "eps_diluted": "Diluted EPS",
    "operating_cash_flow": "Operating cash flow",
    "capex": "Capital expenditures",
    "rnd": "R&D expense",
    "free_cash_flow": "Free cash flow",
    "gross_margin": "Gross margin",
    "operating_margin": "Operating margin",
    "net_margin": "Net margin",
}


class FinancialsAgent(Agent):
    name = "Financials Agent"
    icon = "📊"
    role = "Pulls reported results from SEC EDGAR filings and computes margins and growth"
    reads = ("ticker",)
    writes = ("financials",)
    requires = ()  # hard dependencies; anything else in `reads` is optional
    critical = False

    def run(self, inputs: dict) -> dict:
        sec = self.deps["sec"]
        ticker = inputs["ticker"]
        co = inputs.get("company_info") or sec.lookup(ticker)
        self.log(f"Found {co['name']} (CIK {co['cik']}). Downloading XBRL facts from SEC EDGAR…")
        facts = sec.company_facts(co["cik"])

        series, tags = {}, {}
        for key, tag_list in METRICS.items():
            tag, s = quarterly_series(facts, tag_list)
            if s:
                series[key], tags[key] = s, tag
        if "revenue" not in series:
            raise RuntimeError("SEC filings did not include a usable quarterly revenue series")

        ends = sorted(series["revenue"].keys())[-12:]
        quarters = []
        for e in ends:
            row = {"period_end": e}
            for k, s in series.items():
                row[k] = s.get(e)
            rev = row.get("revenue")
            if rev:
                for num, out in (("gross_profit", "gross_margin"), ("operating_income", "operating_margin"),
                                 ("net_income", "net_margin")):
                    if row.get(num) is not None:
                        row[out] = row[num] / rev
            if row.get("operating_cash_flow") is not None and row.get("capex") is not None:
                row["free_cash_flow"] = row["operating_cash_flow"] - row["capex"]
            quarters.append(row)
        self.log(f"Built {len(quarters)} quarters of reported results (latest: {ends[-1]})")
        return {
            "financials": {
                "company": co["name"],
                "cik": co["cik"],
                "exchange": co.get("exchange"),
                "quarters": quarters,
                "xbrl_tags": tags,
            }
        }


def snapshot(fin: dict | None, period_end: str | None) -> dict:
    """Pick the quarter matching the call, plus prior quarter and year-ago quarter."""
    if not fin or not fin.get("quarters"):
        return {"available": False, "reason": "No SEC data"}
    qs = {q["period_end"]: q for q in fin["quarters"]}
    ends = sorted(qs)
    match = find_period(ends, period_end)
    note = None
    if match is None:
        match = ends[-1]
        from datetime import date
        gap = (date.fromisoformat(period_end) - date.fromisoformat(match)).days
        if gap > 200:  # more than ~2 quarters behind: a data problem, not a filing delay
            note = (f"SEC data for this company only runs through {match}, well before the quarter on the call "
                    f"(ended {period_end}). The company's XBRL tags may not be recognized, so claims can't be verified.")
        else:
            note = (f"The quarter discussed on the call (ended {period_end}) has not been filed with the SEC yet; "
                    f"latest filed quarter is {match}. Claims about the new quarter cannot be verified until the 10-Q/10-K is filed.")
    cur = qs[match]
    prev = qs.get(offset_period(ends, match, 91) or "", {})
    yago = qs.get(offset_period(ends, match, 364) or "", {})

    def chg(a, b):
        return None if a is None or b in (None, 0) else (a - b) / abs(b)

    rows = []
    for k in ["revenue", "gross_profit", "gross_margin", "operating_income", "operating_margin", "net_income",
              "net_margin", "eps_diluted", "operating_cash_flow", "capex", "free_cash_flow", "rnd"]:
        if cur.get(k) is None:
            continue
        is_margin = k.endswith("margin")
        rows.append({
            "key": k,
            "metric": LABELS[k],
            "current": cur.get(k),
            "prior_quarter": prev.get(k),
            "year_ago": yago.get(k),
            # margins: change in percentage points; others: % growth
            "qoq": (cur[k] - prev[k]) if is_margin and prev.get(k) is not None else (None if is_margin else chg(cur[k], prev.get(k))),
            "yoy": (cur[k] - yago[k]) if is_margin and yago.get(k) is not None else (None if is_margin else chg(cur[k], yago.get(k))),
            "kind": "margin" if is_margin else ("per_share" if k == "eps_diluted" else "usd"),
        })
    is_record = None
    revs = [q.get("revenue") for q in fin["quarters"] if q["period_end"] <= match and q.get("revenue")]
    if revs:
        is_record = cur.get("revenue") == max(revs)
    return {
        "available": True,
        "period_end": match,
        "matched_call": note is None,
        "note": note,
        "prior_period_end": prev.get("period_end"),
        "year_ago_period_end": yago.get("period_end"),
        "rows": rows,
        "revenue_is_record_in_window": is_record,
        "window_quarters": len(revs),
    }


def fmt_value(v, kind):
    if v is None:
        return "—"
    if kind == "margin":
        return f"{v*100:.1f}%"
    if kind == "per_share":
        return f"${v:.2f}"
    a = abs(v)
    sign = "-" if v < 0 else ""
    if a >= 1e9:
        return f"{sign}${a/1e9:.2f}B"
    if a >= 1e6:
        return f"{sign}${a/1e6:.1f}M"
    return f"{sign}${a:,.0f}"


def fmt_change(v, kind):
    if v is None:
        return "—"
    if kind == "margin":
        return f"{v*100:+.1f} pts"
    return f"{v*100:+.1f}%"
