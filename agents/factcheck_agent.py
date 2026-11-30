"""Agent 5: Fact-Check Agent.

Takes the claims extracted by the Guidance Agent and the reported numbers from the
Financials Agent and checks each claim against what the company actually filed with
the SEC. Python builds the evidence sheet (exact numbers, growth rates), the LLM
judges whether each claim matches the evidence and explains why, and Python then
works out the credibility score from those verdicts.
"""
from __future__ import annotations

import json

from .base import Agent
from .financials_agent import fmt_change, fmt_value, snapshot

SYSTEM = """You are the Fact-Check Agent in an earnings-call analysis pipeline. You compare what management
SAID on the call against what the company REPORTED in SEC filings (US GAAP, from XBRL).
Verdicts:
- "Supported": the filed numbers match the claim (allow normal rounding, ~1% or 0.2 pts).
- "Partially supported": directionally right but overstated/understated, or only true on a narrower basis.
- "Contradicted": the filed numbers clearly disagree.
- "Non-GAAP": the claim is on an adjusted/non-GAAP basis, so filings can't confirm it directly. Show the GAAP figure for contrast.
- "Unverifiable": the metric is not in the evidence sheet (e.g. segment KPIs, or the quarter isn't filed yet).
One exception to "Contradicted": if the claim's quote or its "definition" field states a definition that differs from
the filed line, for example capital expenditures including finance leases, or growth in constant currency, mark it
"Unverifiable", show the filed figure, and name that definition. Adjusted figures stay "Non-GAAP". Never assume a
definition that management did not state. A gap with no stated difference in definition is "Contradicted".
Be precise. Always quote the filed number you used. Never invent numbers that are not in the evidence sheet."""

PROMPT = """EVIDENCE SHEET (SEC EDGAR, {company}):
Quarter matched: {period} {match_note}
Prior quarter: {prior} | Year-ago quarter: {yago}
{table}
Revenue is the highest in the last {window} filed quarters: {record}

CLAIMS FROM THE CALL:
{claims}

Return JSON:
{{
  "checks": [{{"claim": str, "metric": str, "verdict": "Supported"|"Partially supported"|"Contradicted"|"Non-GAAP"|"Unverifiable",
               "filed_value": str|null, "explanation": str}}],
  "summary": str                  // 2 sentences
}}
"""


class FactCheckAgent(Agent):
    name = "Fact-Check Agent"
    role = "Verifies management's claims against SEC-filed numbers"
    reads = ("guidance", "financials", "transcript")
    writes = ("factcheck", "snapshot")
    requires = ("transcript", "guidance")  # hard dependencies (anything else in `reads` is optional)

    def run(self, inputs: dict) -> dict:
        t, g, fin = inputs["transcript"], inputs["guidance"], inputs.get("financials")
        snap = snapshot(fin, t.get("period_end_date"))
        claims = g.get("claims") or []  # the model can send null where a list belongs
        if not snap.get("available"):
            self.log("No SEC data available, so all claims are marked unverifiable")
            return {"snapshot": snap, "factcheck": {
                "checks": [{"claim": c["claim"], "metric": c.get("metric"), "verdict": "Unverifiable",
                            "filed_value": None, "explanation": "SEC financial data could not be retrieved."} for c in claims],
                "credibility_score": None, "summary": "Financial filings were unavailable, so claims could not be verified."}}
        if not claims:
            self.log("No checkable claims were extracted")
            return {"snapshot": snap, "factcheck": {"checks": [], "credibility_score": None,
                                                    "summary": "Management made no specific, checkable claims about reported results."}}

        table = "\n".join(
            f"- {r['metric']}: {fmt_value(r['current'], r['kind'])} | prior qtr {fmt_value(r['prior_quarter'], r['kind'])} "
            f"({fmt_change(r['qoq'], r['kind'])}) | year ago {fmt_value(r['year_ago'], r['kind'])} ({fmt_change(r['yoy'], r['kind'])})"
            + (" [ESTIMATE: annual EPS minus nine-month EPS. The reported quarterly EPS can differ by a few cents, "
               "so do not mark an EPS claim Contradicted over a small gap]" if r.get("estimated") else "")
            for r in snap["rows"]
        )
        self.log(f"Checking {len(claims)} claims against filed results for quarter ended {snap['period_end']}")
        out = self.llm.json(SYSTEM, PROMPT.format(
            company=fin.get("company"), period=snap["period_end"],
            match_note="(matches the call)" if snap["matched_call"] else f"(NOTE: {snap['note']})",
            prior=snap.get("prior_period_end") or "n/a", yago=snap.get("year_ago_period_end") or "n/a",
            table=table, window=snap["window_quarters"], record=snap["revenue_is_record_in_window"],
            claims=json.dumps([{k: c.get(k) for k in ("claim", "quote", "definition", "metric", "stated_value", "unit", "comparison", "basis")}
                               for c in claims], indent=1),
        ), max_tokens=6000)
        out["checks"] = [c for c in out.get("checks") or [] if isinstance(c, dict)]  # the model can send null or a stray string
        # The score is arithmetic on the verdicts, not the model's opinion. A supported claim counts 1, a partially
        # supported claim counts half and a contradicted claim counts 0, as a share of the claims that were tested
        # against a filed number. With nothing tested there is no score.
        verdicts = [c.get("verdict") for c in out["checks"]]
        tested = sum(v in ("Supported", "Partially supported", "Contradicted") for v in verdicts)
        out["credibility_score"] = (round(100 * (verdicts.count("Supported") + 0.5 * verdicts.count("Partially supported")) / tested)
                                    if tested else None)
        tally = {}
        for c in out["checks"]:
            tally[c.get("verdict")] = tally.get(c.get("verdict"), 0) + 1
        self.log("Verdicts: " + ", ".join(f"{v} {k}" for k, v in tally.items()))
        return {"factcheck": out, "snapshot": snap}
