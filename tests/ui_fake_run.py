"""UI smoke test with FAKE data sources and a FAKE model (no keys, no network).

    streamlit run tests/ui_fake_run.py

Only for checking layout. The real app (app.py) never uses these fakes.
"""
import os
import runpy
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
os.chdir(ROOT)

import core.llm as llm_mod  # noqa: E402
import data_sources.roic as roic_mod  # noqa: E402
import data_sources.sec_edgar as sec_mod  # noqa: E402
from test_pipeline import TRANSCRIPT, FakeSec, _facts  # noqa: E402


class SlowSec(FakeSec):
    def __init__(self, *a, **k):
        pass

    def companies(self):  # a few made-up listings so the ticker suggestions can be tried
        return {"NVDA": "NVIDIA CORP", "NVO": "NOVO NORDISK A S", "NVR": "NVR INC", "AAPL": "Apple Inc.", "AAL": "American Airlines Group Inc.",
                "COST": "COSTCO WHOLESALE CORP /NEW", "COIN": "Coinbase Global, Inc.", "MSFT": "MICROSOFT CORP", "GOOG": "Alphabet Inc.",
                "STOP": "Test: the whole run fails", "PART": "Test: one agent fails"}

    def company_facts(self, cik):
        time.sleep(1.5)
        f = _facts()
        g = f["facts"]["us-gaap"]
        rev = [x for x in g["Revenues"]["units"]["USD"] if 80 <= (int(x["end"][5:7]) - int(x["start"][5:7]) + 1) * 30 <= 100]
        for tag, pct in (("GrossProfit", .6), ("OperatingIncomeLoss", .22), ("NetIncomeLoss", .17)):
            g[tag] = {"units": {"USD": [dict(x, val=x["val"] * (pct + i * .004)) for i, x in enumerate(rev)]}}
        return f


class SlowRoic:
    def __init__(self, *a, **k):
        pass

    def latest_transcript(self, ticker, exchange=None, which=0):
        time.sleep(1)
        if ticker == "STOP":  # type STOP as the ticker to see a run that fails outright, and its error popup
            raise RuntimeError("Fake transcript failure, to test the error popup.")
        RichFakeLLM.fail_tone = ticker == "PART"  # type PART to see one agent fail while the rest finish
        return {"text": TRANSCRIPT, "period_end_date": "2025-12-31", "fiscal_year": 2025, "fiscal_quarter": 4, "source": "fake"}


class RichFakeLLM:
    def __init__(self, *a, **k):
        pass

    def json(self, system, prompt, max_tokens=0):
        time.sleep(1.2)
        if "Transcript Agent" in system:
            return {"company": "TestCo Inc. (FAKE)", "fiscal_period": "Q4 FY2025",
                    "participants": [{"name": "Pat Lee", "title": "CEO", "side": "management"},
                                     {"name": "Sam Ruiz", "title": "CFO", "side": "management"},
                                     {"name": "Jane Doe", "title": "Example Securities", "side": "analyst"}],
                    "qa_start_snippet": "We will now begin the question-and-answer session.",
                    "analyst_questions": [{"analyst": "Jane Doe", "firm": "Example Securities", "topic": "Margins",
                                           "summary": "Asked for margin outlook."}]}
        if "Guidance" in system:
            return {"headline": "Fake headline for layout testing.",
                    "guidance": [{"metric": "Revenue", "period": "Q1 FY2026", "low": 172, "high": 178, "unit": "USD millions",
                                  "direction": "raised", "quote": "We expect revenue of 172 to 178 million."}],
                    "kpis": [{"name": "Customers", "value": 1200, "unit": "count", "change": "+8% YoY", "quote": "1,200 customers"}],
                    "strategic_themes": [{"theme": "Pricing", "detail": "Fake detail"}, {"theme": "Expansion", "detail": "Fake detail"},
                                         {"theme": "Costs", "detail": "Fake detail"}],
                    "claims": [{"claim": "Record revenue of $170M", "metric": "revenue", "quote": "Revenue was a record $170 million",
                                "speaker": "CFO"},
                               {"claim": "Revenue up 13% YoY", "metric": "revenue", "quote": "up 13% year over year", "speaker": "CFO"},
                               {"claim": "Adjusted margin 30%", "metric": "operating_margin", "quote": "adjusted margin of 30%", "speaker": "CFO"}]}
        if "Tone Agent" in system:
            if getattr(self, "fail_tone", False):
                raise llm_mod.LLMError("Fake model failure, to test the error popup.")
            return {"overall_score": 0.42, "prepared_score": 0.65, "qa_score": 0.12, "confidence_label": "Confident",
                    "tone_shift": "Fake: confident script, more guarded in Q&A.",
                    "themes": [{"theme": "Demand", "score": 0.7, "note": "fake"}, {"theme": "Margins", "score": -0.3, "note": "fake"},
                               {"theme": "Costs", "score": -0.1, "note": "fake"}, {"theme": "Product", "score": 0.5, "note": "fake"}],
                    "evasive_answers": [{"analyst": "Jane Doe", "topic": "Margin outlook", "why": "Declined to quantify",
                                         "quote": "We don't want to get ahead of ourselves."}],
                    "red_flags": [{"flag": "Headwinds mentioned", "quote": "we see some headwinds"}],
                    "green_flags": [{"flag": "Record revenue", "quote": "Revenue was a record"}]}
        if "Fact-Check" in system:
            return {"checks": [{"claim": "Record revenue of $170M", "verdict": "Supported", "filed_value": "$170.0M",
                                "explanation": "Highest in the filed window."},
                               {"claim": "Revenue up 13% YoY", "verdict": "Contradicted", "filed_value": "+21.4% YoY",
                                "explanation": "Filed growth is 21.4%, not 13%."},
                               {"claim": "Adjusted margin 30%", "verdict": "Non-GAAP", "filed_value": None,
                                "explanation": "Adjusted figure, with no GAAP operating income in evidence."}],
                    "summary": "Fake summary for layout testing."}
        if "Report Agent" in system:
            return {"signal": "Positive", "signal_reason": "Fake reason for layout testing.",
                    "tldr": ["Fake bullet one.", "Fake bullet two.", "Fake bullet three."],
                    "sections": {"results": "Fake results paragraph.", "guidance": "Fake guidance paragraph.",
                                 "credibility": "Fake credibility paragraph.", "tone": "Fake tone paragraph.",
                                 "risks": "- Fake risk 1\n- Fake risk 2"},
                    "watch_next_quarter": ["Fake watch item 1", "Fake watch item 2"]}
        raise AssertionError(system[:40])


llm_mod.LLM = RichFakeLLM
sec_mod.SecEdgarClient = SlowSec
roic_mod.RoicClient = SlowRoic
os.environ.setdefault("ANTHROPIC_API_KEY", "fake")
os.environ.setdefault("ROIC_API_KEY", "fake")
os.environ.setdefault("SEC_USER_AGENT", "Test test@example.com")
os.environ.setdefault("CAPTCHA", "off")  # run with CAPTCHA=on to see the captcha step
runpy.run_path(os.path.join(ROOT, "app.py"), run_name="__main__")
