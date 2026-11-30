"""roic.ai earnings-call client. A free API key reads the latest 2 calls per company.

Docs: https://www.roic.ai/api/docs/earnings-calls
"""
from __future__ import annotations

import requests

BASE = "https://api.roic.ai/v3.0.0"

EXCHANGE_PREFIX = {"nasdaq": "NASDAQ", "nyse": "NYSE", "cboe": "CBOE", "otc": "OTC"}


class Busy(RuntimeError):
    """roic.ai turned the request away for coming too soon after the last few."""


class Missing(RuntimeError):
    """roic.ai has no company under that exchange and ticker."""


class RoicClient:
    def __init__(self, api_key: str, session: requests.Session | None = None):
        if not api_key:
            raise ValueError("Missing roic.ai API key")
        self.key = api_key
        self.s = session or requests.Session()

    def _get(self, path: str, **params) -> dict:
        try:
            r = self.s.get(BASE + path, params={"apikey": self.key, **params}, timeout=30)
        except requests.RequestException as e:
            # requests puts the full URL, API key included, in its error text, so keep that off the screen
            raise RuntimeError(f"Could not reach roic.ai ({type(e).__name__})") from None
        if r.status_code == 429:  # the free plan allows only a few requests a minute
            raise Busy("The transcript service is busy. Its free plan allows only a few requests a minute. "
                       "Wait a minute, then try again.")
        if r.status_code == 404:
            raise Missing("roic.ai has no record of that company")
        if r.status_code != 200:
            raise RuntimeError(f"roic.ai returned HTTP {r.status_code}: {r.text[:200]}")
        return r.json()

    def list_calls(self, ticker: str, exchange: str | None = None, limit: int = 2) -> list[dict]:
        """Try the SEC-reported exchange first, then the common US exchanges."""
        prefixes = []
        if exchange:
            prefixes.append(EXCHANGE_PREFIX.get(exchange.lower(), exchange.upper()))
        prefixes += [p for p in ("NASDAQ", "NYSE") if p not in prefixes]
        last_err = None
        for p in prefixes:
            try:
                # the SEC writes a share class as BRK-B, and roic.ai writes it as BRK.B
                data = self._get("/company-events", identifier=f"{p}:{ticker.upper().replace('-', '.')}", limit=limit)
            except Busy:
                raise  # trying the next exchange would only spend another request
            except Missing:
                continue  # not on this exchange, or not covered at all (funds, for one)
            except RuntimeError as e:
                last_err = e
                continue
            calls = [c for c in data.get("data", []) if c.get("transcripts")]
            if calls:
                return calls
        if last_err:
            raise last_err
        return []

    def raw_transcript(self, transcript_id: str) -> dict:
        return self._get(f"/documents/transcripts/{transcript_id}/raw")

    def latest_transcript(self, ticker: str, exchange: str | None = None, which: int = 0) -> dict:
        """which=0 -> most recent call, 1 -> the one before (free tier max)."""
        calls = self.list_calls(ticker, exchange)
        if not calls:
            raise RuntimeError(f"No earnings call was found for {ticker}. The transcript service covers most US-listed "
                               "companies, but not funds and not companies that hold no earnings calls. "
                               "Choose Upload / paste to use a transcript of your own.")
        calls.sort(key=lambda c: c.get("period_end_date") or "", reverse=True)
        call = calls[min(which, len(calls) - 1)]
        raw_id = next((t["id"] for t in call["transcripts"] if t["id"].startswith("trraw_")), None)
        if not raw_id:
            raise RuntimeError("Call found but no raw transcript is available")
        doc = self.raw_transcript(raw_id)
        return {
            "text": doc.get("text", ""),
            "fiscal_year": call.get("fiscal_year"),
            "fiscal_quarter": call.get("fiscal_quarter"),
            "period_end_date": call.get("period_end_date"),
            "release_date": call.get("release_date"),
            "source": "roic.ai",
        }
