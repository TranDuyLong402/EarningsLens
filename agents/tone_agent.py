"""Agent 4 — Tone Agent.

Two layers:
1. A quantitative lexicon pass (Python) that counts hedging and confidence language
   per 1,000 words in prepared remarks vs. Q&A — scripted remarks vs. live answers.
2. An LLM pass that scores sentiment by theme and flags evasive answers to analysts.
"""
from __future__ import annotations

import re

from .base import Agent, clip

HEDGE = ["may", "might", "could", "uncertain", "uncertainty", "challenging", "headwind", "headwinds",
         "difficult", "volatile", "volatility", "cautious", "softness", "pressure", "risk", "risks",
         "approximately", "somewhat", "potentially", "we believe", "we think", "hopefully", "too early",
         "remains to be seen", "not going to comment", "don't want to get ahead"]
CONFIDENT = ["record", "strong", "strength", "confident", "accelerat", "exceeded", "outperform", "momentum",
             "robust", "best ever", "all-time", "beat", "excited", "tremendous", "exceptional"]

SYSTEM = """You are the Tone Agent in an earnings-call analysis pipeline. You analyze HOW management
communicates, not what the numbers are. Be specific and evidence-based; cite short verbatim quotes
(under 20 words). Scores run from -1.0 (very negative) to +1.0 (very positive).
An "evasive answer" is one where an executive does not directly answer an analyst's question
(pivots, gives a non-answer, declines to quantify, or answers a different question)."""

PROMPT = """Company: {company} ({period})

Lexicon stats already computed (per 1,000 words):
  prepared remarks: hedging {hp:.1f}, confident {cp:.1f}
  analyst Q&A:      hedging {hq:.1f}, confident {cq:.1f}

Return JSON:
{{
  "overall_score": number,
  "prepared_score": number,
  "qa_score": number,
  "confidence_label": "Very confident"|"Confident"|"Balanced"|"Cautious"|"Defensive",
  "tone_shift": str,     // one sentence on how tone changed from script to live Q&A
  "themes": [{{"theme": str, "score": number, "note": str}}],   // 4-7 themes
  "evasive_answers": [{{"analyst": str, "topic": str, "why": str, "quote": str}}],
  "red_flags": [{{"flag": str, "quote": str}}],
  "green_flags": [{{"flag": str, "quote": str}}]
}}

PREPARED REMARKS:
{prepared}

ANALYST Q&A:
{qa}
"""


def lexicon_rates(text: str) -> dict:
    words = max(len(text.split()), 1)
    low = text.lower()

    def count(terms):
        n = 0
        for t in terms:
            if " " in t or t.endswith("t"):
                n += len(re.findall(re.escape(t), low))
            else:
                n += len(re.findall(rf"\b{re.escape(t)}\b", low))
        return n

    return {"words": words, "hedge_per_k": count(HEDGE) * 1000 / words, "confident_per_k": count(CONFIDENT) * 1000 / words}


class ToneAgent(Agent):
    name = "Tone Agent"
    icon = "🧭"
    role = "Scores management sentiment and flags hedging and evasive answers"
    reads = ("transcript",)
    writes = ("tone",)
    requires = ("transcript",)  # hard dependencies; anything else in `reads` is optional

    def run(self, inputs: dict) -> dict:
        t = inputs["transcript"]
        lp, lq = lexicon_rates(t["prepared"]), lexicon_rates(t["qa"] or " ")
        self.log(f"Lexicon pass: hedging {lp['hedge_per_k']:.1f}/1k words scripted vs "
                 f"{lq['hedge_per_k']:.1f}/1k in Q&A. Running sentiment model…")
        out = self.llm.json(
            SYSTEM,
            PROMPT.format(company=t["company"], period=t["fiscal_period"],
                          hp=lp["hedge_per_k"], cp=lp["confident_per_k"],
                          hq=lq["hedge_per_k"], cq=lq["confident_per_k"],
                          prepared=clip(t["prepared"], 90_000), qa=clip(t["qa"], 60_000) or "(no Q&A section)"),
            max_tokens=5000,
        )
        out["lexicon"] = {"prepared": lp, "qa": lq}
        for k in ("themes", "evasive_answers", "red_flags", "green_flags"):
            out.setdefault(k, [])
        self.log(f"Tone: {out.get('confidence_label', '?')} (score {out.get('overall_score', 0):+.2f}); "
                 f"{len(out['evasive_answers'])} evasive answers flagged")
        return {"tone": out}
