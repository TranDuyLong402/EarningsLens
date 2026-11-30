"""Offline tests: fake HTTP + fake LLM, so the pipeline logic can be checked without keys.

Run:  python -m pytest -q   (from the project root)
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agents.financials_agent import snapshot
from core.orchestrator import Orchestrator
from data_sources.sec_edgar import quarterly_series

# --- fixture: a fictional company "TESTCO" with 10-Q (3-month + YTD) and 10-K facts ------------
FY = [("2024-01-01", "2024-03-31", "2024-06-30", "2024-09-30", "2024-12-31"),
      ("2025-01-01", "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31")]
REV = {2024: [100, 110, 120, 140], 2025: [125, 135, 150, 170]}
OCF = {2024: [20, 25, 30, 40], 2025: [26, 30, 35, 45]}


def _facts():
    rev, ocf, eps = [], [], []
    for (start, q1, q2, q3, q4), yr in zip(FY, (2024, 2025)):
        ends = [q1, q2, q3, q4]
        starts = [start, "%s-04-01" % yr, "%s-07-01" % yr, "%s-10-01" % yr]
        for i in range(3):  # 10-Q: 3-month revenue + YTD cash flow
            rev.append({"start": starts[i], "end": ends[i], "val": REV[yr][i] * 1e6, "filed": f"{yr}-11-01"})
            ocf.append({"start": start, "end": ends[i], "val": sum(OCF[yr][: i + 1]) * 1e6, "filed": f"{yr}-11-01"})
            eps.append({"start": starts[i], "end": ends[i], "val": REV[yr][i] / 100, "filed": f"{yr}-11-01"})
        # 10-K: annual only -> Q4 must be derived
        rev.append({"start": start, "end": q4, "val": sum(REV[yr]) * 1e6, "filed": f"{yr+1}-02-01"})
        rev.append({"start": start, "end": q3, "val": sum(REV[yr][:3]) * 1e6, "filed": f"{yr}-11-01"})
        ocf.append({"start": start, "end": q4, "val": sum(OCF[yr]) * 1e6, "filed": f"{yr+1}-02-01"})
    return {"facts": {"us-gaap": {
        "Revenues": {"units": {"USD": rev}},
        "NetCashProvidedByUsedInOperatingActivities": {"units": {"USD": ocf}},
        "EarningsPerShareDiluted": {"units": {"USD/shares": eps}},
    }}}


def test_quarterly_series_derives_q4_and_ytd():
    _, rev = quarterly_series(_facts(), ["Revenues"])
    assert rev["2025-12-31"] == 170e6 and rev["2024-12-31"] == 140e6
    _, ocf = quarterly_series(_facts(), ["NetCashProvidedByUsedInOperatingActivities"])
    assert ocf["2025-06-30"] == 30e6 and ocf["2025-12-31"] == 45e6


class FakeSec:
    def lookup(self, t):
        return {"cik": 1, "name": "TestCo Inc.", "ticker": t, "exchange": "Nasdaq"}

    def company_facts(self, cik):
        return _facts()


TRANSCRIPT = ("Good afternoon and welcome. Revenue was a record $170 million, up 13% year over year. "
              "We remain confident but see some headwinds. " * 80
              + "Operator: We will now begin the question-and-answer session. Our first question comes from Jane Doe. "
              + "Jane: Can you quantify margins? CEO: We don't want to get ahead of ourselves. " * 40)


class FakeLLM:
    def json(self, system, prompt, max_tokens=0):
        if "Transcript Agent" in system:
            return {"company": "TestCo", "fiscal_period": "Q4 FY2025", "participants": [{"name": "CEO", "side": "management"}],
                    "qa_start_snippet": "We will now begin the question-and-answer session.", "analyst_questions": []}
        if "Guidance" in system:
            return {"headline": "Record revenue", "guidance": [], "kpis": [], "strategic_themes": [],
                    "claims": [{"claim": "Record revenue of $170M up 13% YoY", "metric": "revenue", "stated_value": 170,
                                "unit": "USD millions", "comparison": "yoy", "basis": "GAAP"}]}
        if "Tone Agent" in system:
            return {"overall_score": 0.4, "confidence_label": "Confident", "themes": []}
        if "Fact-Check" in system:
            assert "$170.0M" in prompt and "+21.4%" in prompt  # evidence sheet built from SEC data
            return {"checks": [{"claim": "Record revenue", "verdict": "Partially supported",
                                "filed_value": "$170.0M, +21.4% YoY"}], "credibility_score": 70, "summary": "ok"}
        if "Report Agent" in system:
            return {"signal": "Positive", "tldr": ["a", "b", "c"], "sections": {}}
        raise AssertionError(system[:50])


class FakeRoic:
    def latest_transcript(self, ticker, exchange=None, which=0):
        return {"text": TRANSCRIPT, "period_end_date": "2025-12-31", "fiscal_year": 2025, "fiscal_quarter": 4, "source": "fake"}


def test_full_pipeline_runs_and_hands_off():
    orch = Orchestrator(FakeLLM(), FakeSec(), FakeRoic())
    events = list(orch.run("TEST"))
    final = events[-1]
    assert final.kind == "finished" and final.data["ok"], [(e.kind, e.agent, e.message) for e in events]
    ctx = final.data["context"]
    assert ctx["transcript"]["qa"].startswith("Operator") is False  # split happens at the snippet
    assert ctx["transcript"]["qa"].startswith("We will now begin")
    assert ctx["snapshot"]["period_end"] == "2025-12-31" and ctx["snapshot"]["matched_call"]
    assert ctx["report"]["signal"] == "Positive"
    started = [e.agent for e in events if e.kind == "start"]
    assert len(set(started)) == 7  # orchestrator + 6 agents


def test_financials_failure_degrades_gracefully():
    class BrokenSec(FakeSec):
        def company_facts(self, cik):
            raise RuntimeError("SEC down")

    llm = FakeLLM()
    orig = llm.json
    llm.json = lambda s, p, max_tokens=0: (_ for _ in ()).throw(AssertionError("should not call LLM")) if "Fact-Check" in s else orig(s, p)
    events = list(Orchestrator(llm, BrokenSec(), FakeRoic()).run("TEST"))
    final = events[-1]
    assert final.data["ok"] and "Financials Agent" in final.data["failed"]
    assert final.data["context"]["factcheck"]["checks"][0]["verdict"] == "Unverifiable"


def test_unfiled_quarter_is_flagged():
    fin = {"quarters": [{"period_end": "2025-09-30", "revenue": 1.0}]}
    snap = snapshot(fin, "2025-12-31")
    assert snap["available"] and not snap["matched_call"] and "not been filed" in snap["note"]
