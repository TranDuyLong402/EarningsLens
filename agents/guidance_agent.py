"""Agent 3: Guidance & KPI Agent.

Reads the transcript like an equity analyst and extracts every forward-looking
guidance item, every operating KPI, and every checkable claim management made
about the quarter's results. Claims are tagged to a financial metric so the
Fact-Check Agent can test them against SEC filings.
"""
from __future__ import annotations

from .base import Agent, clip

SYSTEM = """You are the Guidance & KPI Agent in an earnings-call analysis pipeline.
You read like a sell-side equity analyst. Extract facts, not opinions.
Rules:
- Only extract what is actually said in the transcript. Every item needs a short verbatim quote (under 25 words).
- "guidance" = forward-looking targets (next quarter / full year / long-term).
- "kpis" = operating metrics disclosed (users, units, backlog, same-store sales, segment revenue, etc.).
- "claims" = statements about THIS quarter's results that can be checked against filed financial statements
  (revenue, margins, net income, EPS, cash flow, capex, R&D, growth rates, "record" results).
  Tag each claim with metric in: revenue, gross_profit, gross_margin, operating_income, operating_margin,
  net_income, net_margin, eps_diluted, operating_cash_flow, free_cash_flow, capex, rnd, other.
  Mark basis as "GAAP", "non-GAAP", or "unclear" (adjusted / non-GAAP / excluding items => non-GAAP).
  If a speaker says anywhere in the call how a claimed figure is defined (for example that capital expenditures
  include finance leases, or that growth is in constant currency), put that in "definition" in their words. Otherwise null.
- Express numbers as plain numbers in the stated unit (e.g. 35.1 with unit "USD billions", 42.5 with unit "%").
"""

PROMPT = """Company: {company} ({period})

Return JSON:
{{
  "headline": str,   // one sentence: the single most important thing management said
  "guidance": [{{"metric": str, "period": str, "low": number|null, "high": number|null, "unit": str,
                 "direction": "raised"|"lowered"|"maintained"|"initiated"|"unclear", "quote": str}}],
  "kpis": [{{"name": str, "value": number|null, "unit": str, "change": str|null, "quote": str}}],
  "claims": [{{"claim": str, "metric": str, "stated_value": number|null, "unit": str,
               "comparison": "yoy"|"qoq"|"record"|"absolute"|"other", "basis": "GAAP"|"non-GAAP"|"unclear",
               "definition": str|null, "speaker": str, "quote": str}}],
  "strategic_themes": [{{"theme": str, "detail": str}}]   // 3-6 themes management emphasized
}}

PREPARED REMARKS:
{prepared}

ANALYST Q&A:
{qa}
"""


class GuidanceAgent(Agent):
    name = "Guidance & KPI Agent"
    role = "Extracts forward guidance, operating KPIs, and checkable management claims"
    reads = ("transcript",)
    writes = ("guidance",)
    requires = ("transcript",)  # hard dependencies (anything else in `reads` is optional)

    def run(self, inputs: dict) -> dict:
        t = inputs["transcript"]
        self.log("Reading prepared remarks and Q&A for guidance, KPIs and claims")
        out = self.llm.json(
            SYSTEM,
            PROMPT.format(company=t["company"], period=t["fiscal_period"],
                          prepared=clip(t["prepared"], 90_000), qa=clip(t["qa"], 60_000) or "(no Q&A section)"),
            max_tokens=8000,
        )
        for k in ("guidance", "kpis", "claims", "strategic_themes"):
            out.setdefault(k, [])
        self.log(f"Extracted {len(out['guidance'])} guidance items, {len(out['kpis'])} KPIs, "
                 f"{len(out['claims'])} checkable claims")
        return {"guidance": out}
