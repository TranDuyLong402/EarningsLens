"""Agent 1: Transcript Agent.

Gets the earnings-call transcript (live from roic.ai, or from the user's upload),
then uses the LLM to identify who is speaking and where analyst Q&A begins, and
splits the call into Prepared Remarks vs. Q&A for the downstream agents.
"""
from __future__ import annotations

import re

from .base import Agent, clip

SYSTEM = """You are the Transcript Agent in an earnings-call analysis pipeline.
You receive a raw earnings call transcript (it may have no speaker labels).
Your job is structure, not opinion. Identify:
- the company name and the fiscal period discussed
- every participant: name, title/firm, and side ("management", "analyst", or "operator")
- the exact point where analyst Q&A begins, given as a VERBATIM snippet of 8-15 words
  copied character-for-character from the transcript at the start of the Q&A section
- each analyst question: analyst name, firm, topic (2-5 words), and a one-sentence summary
"""

PROMPT = """Ticker: {ticker}

Return JSON with this shape:
{{
  "company": str,
  "fiscal_period": str,             // e.g. "Q3 FY2026"
  "participants": [{{"name": str, "title": str, "side": "management"|"analyst"|"operator"}}],
  "qa_start_snippet": str | null,   // verbatim 8-15 words where Q&A starts, null if no Q&A
  "analyst_questions": [{{"analyst": str, "firm": str, "topic": str, "summary": str}}]
}}

TRANSCRIPT:
{text}
"""

QA_FALLBACK = re.compile(
    r"(question[- ]and[- ]answer session|we will now (?:begin|open)[^.]{0,40}question|"
    r"(?:our|the) first question (?:comes|is) from|open (?:up )?the (?:call|line) for questions)",
    re.I,
)


class TranscriptAgent(Agent):
    name = "Transcript Agent"
    role = "Fetches the call transcript and splits it into prepared remarks vs. analyst Q&A"
    reads = ("ticker", "exchange", "uploaded_transcript", "which_call")
    writes = ("transcript",)
    requires = ()  # hard dependencies (anything else in `reads` is optional)
    critical = True

    def run(self, inputs: dict) -> dict:
        ticker = inputs["ticker"]
        uploaded = inputs.get("uploaded_transcript")
        if uploaded:
            self.log("Using the transcript you provided")
            meta = {"text": uploaded, "period_end_date": inputs.get("period_end_override"), "source": "upload"}
        else:
            roic = self.deps.get("roic")
            if roic is None:
                raise RuntimeError("No transcript uploaded and no roic.ai key configured")
            self.log(f"Pulling latest earnings call for {ticker} from roic.ai")
            meta = roic.latest_transcript(ticker, inputs.get("exchange"), inputs.get("which_call", 0))
        text = (meta.get("text") or "").strip()
        if len(text) < 2000:
            raise RuntimeError("Transcript is too short to analyze (under 2,000 characters)")
        words = len(text.split())
        self.log(f"Transcript loaded: {words:,} words. Mapping speakers and Q&A")

        info = self.llm.json(SYSTEM, PROMPT.format(ticker=ticker, text=clip(text, 160_000)), max_tokens=4000)

        prepared, qa = self._split(text, info.get("qa_start_snippet"))
        self.log(
            f"Found {len(info.get('participants', []))} participants, "
            f"{len(info.get('analyst_questions', []))} analyst questions"
        )
        return {
            "transcript": {
                "full_text": text,
                "prepared": prepared,
                "qa": qa,
                "word_count": words,
                "company": info.get("company") or ticker,
                "fiscal_period": info.get("fiscal_period")
                or (f"Q{meta.get('fiscal_quarter')} FY{meta.get('fiscal_year')}" if meta.get("fiscal_quarter") else ""),
                "period_end_date": meta.get("period_end_date"),
                "release_date": meta.get("release_date"),
                "participants": info.get("participants", []),
                "analyst_questions": info.get("analyst_questions", []),
                "source": meta.get("source"),
            }
        }

    @staticmethod
    def _split(text: str, snippet: str | None) -> tuple[str, str]:
        idx = -1
        if snippet and snippet.strip():
            idx = text.find(snippet)
            if idx < 0:  # tolerate whitespace / case differences
                pat = r"\s+".join(re.escape(w) for w in snippet.split()[:8])
                m = re.search(pat, text, re.I)
                idx = m.start() if m else -1
        if idx < 0:
            # The operator's opening line often mentions the Q&A session to come, so a match in the
            # first tenth of the call is not where Q&A starts.
            m = next((m for m in QA_FALLBACK.finditer(text) if m.start() > len(text) * 0.1), None)
            idx = m.start() if m else -1
        if idx <= 0:
            return text, ""
        return text[:idx].strip(), text[idx:].strip()
