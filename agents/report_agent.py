"""Agent 6 — Report Agent.

Synthesizes every upstream agent's output into an investor brief: a bottom-line
signal, the key numbers, guidance, credibility, tone, risks, and what to watch.
"""
from __future__ import annotations

import json

from .base import Agent
from .financials_agent import fmt_change, fmt_value

SYSTEM = """You are the Report Agent. You write the final investor brief for an earnings call, synthesizing the
work of specialist agents (transcript structure, SEC financials, guidance extraction, tone analysis, fact-checking).
Write like a concise buy-side analyst: plain English, specific numbers, no hype, no filler.
Ground every statement in the inputs you are given. Do not invent figures.
This is an analytical summary, not investment advice: describe the signal, do not tell anyone to buy or sell."""

PROMPT = """INPUTS
Company: {company} | Period: {period}
Reported results (SEC): {fin}
Guidance & KPIs: {guidance}
Tone: {tone}
Fact-check: {factcheck}

Return JSON:
{{
  "signal": "Positive"|"Mixed"|"Negative",
  "signal_reason": str,                 // one sentence
  "tldr": [str, str, str],              // three bullets, each under 25 words
  "sections": {{
     "results": str,       // markdown, 1 short paragraph on what was reported
     "guidance": str,      // markdown, what management expects next and whether it changed
     "credibility": str,   // markdown, how management's claims held up vs filings
     "tone": str,          // markdown, how management sounded, esp. scripted vs Q&A
     "risks": str          // markdown bullet list, 3-5 risks raised or implied
  }},
  "watch_next_quarter": [str]          // 3-4 specific things to track
}}
"""


class ReportAgent(Agent):
    name = "Report Agent"
    icon = "📝"
    role = "Synthesizes all agent outputs into the final investor brief"
    reads = ("transcript", "guidance", "tone", "factcheck", "snapshot", "financials")
    writes = ("report",)
    requires = ("transcript",)  # hard dependencies; anything else in `reads` is optional

    def run(self, inputs: dict) -> dict:
        t, g, tone, fc, snap = (inputs.get(k) or {} for k in ("transcript", "guidance", "tone", "factcheck", "snapshot"))
        fin_lines = "n/a"
        if snap.get("available"):
            fin_lines = f"quarter ended {snap['period_end']}" + (f" (NOTE: {snap['note']})" if snap.get("note") else "") + "; " + "; ".join(
                f"{r['metric']} {fmt_value(r['current'], r['kind'])} (YoY {fmt_change(r['yoy'], r['kind'])}, QoQ {fmt_change(r['qoq'], r['kind'])})"
                for r in snap["rows"])
        slim_tone = {k: tone.get(k) for k in ("overall_score", "prepared_score", "qa_score", "confidence_label",
                                               "tone_shift", "themes", "evasive_answers", "red_flags", "green_flags")}
        self.log("Writing the investor brief…")
        out = self.llm.json(SYSTEM, PROMPT.format(
            company=t.get("company"), period=t.get("fiscal_period"), fin=fin_lines,
            guidance=json.dumps({k: g.get(k) for k in ("headline", "guidance", "kpis", "strategic_themes")})[:20000],
            tone=json.dumps(slim_tone)[:12000], factcheck=json.dumps(fc)[:15000],
        ), max_tokens=5000)
        out.setdefault("sections", {})
        self.log(f"Brief complete — overall signal: {out.get('signal', '?')}")
        return {"report": out}
