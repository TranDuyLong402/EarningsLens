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


def test_no_score_when_no_claim_could_be_tested():
    llm = FakeLLM()
    orig = llm.json
    untested = {"checks": [{"claim": "Record revenue", "verdict": "Unverifiable"}, {"claim": "Adjusted margin", "verdict": "Non-GAAP"}],
                "credibility_score": 60, "summary": "nothing filed yet"}
    llm.json = lambda s, p, max_tokens=0: untested if "Fact-Check" in s else orig(s, p)
    final = list(Orchestrator(llm, FakeSec(), FakeRoic()).run("TEST"))[-1]
    assert final.data["ok"] and final.data["context"]["factcheck"]["credibility_score"] is None


def test_unfiled_quarter_is_flagged():
    fin = {"quarters": [{"period_end": "2025-09-30", "revenue": 1.0}]}
    snap = snapshot(fin, "2025-12-31")
    assert snap["available"] and not snap["matched_call"] and "not in the SEC's data yet" in snap["note"]


def test_costco_shaped_year_keeps_q4():
    """12/12/12/16-week fiscal years: the 16-week Q4 must still be derived (annual minus 36-week YTD)."""
    from datetime import date, timedelta

    facts, start = [], date(2024, 9, 2)
    for vals in ([100, 110, 120, 160], [105, 115, 125, 170]):
        s, ytd, fy_start = start, 0, start
        for i, (weeks, v) in enumerate(zip((12, 12, 12, 16), vals)):
            e = s + timedelta(weeks=weeks, days=-1)
            ytd += v
            if i < 3:
                facts.append({"start": s.isoformat(), "end": e.isoformat(), "val": v, "filed": "2026-10-01"})
            if i:  # year-to-date (for Q4 this is the only fact, the 10-K's annual figure)
                facts.append({"start": fy_start.isoformat(), "end": e.isoformat(), "val": ytd, "filed": "2026-10-01"})
            s = e + timedelta(days=1)
        start = s
    derived = set()
    _, rev = quarterly_series({"facts": {"us-gaap": {"Revenues": {"units": {"USD": facts}}}}}, ["Revenues"], derived)
    assert list(rev.values()) == [100, 110, 120, 160, 105, 115, 125, 170]
    assert len(derived) == 2  # only the two Q4s were worked out by subtraction
    snap = snapshot({"quarters": [{"period_end": e, "revenue": v} for e, v in rev.items()]}, max(rev))
    assert snap["matched_call"] and snap["prior_period_end"] and snap["year_ago_period_end"]


def test_transcript_without_a_date_is_not_called_a_match():
    fin = {"quarters": [{"period_end": "2025-09-30", "revenue": 1.0}]}
    snap = snapshot(fin, None)
    assert snap["available"] and not snap["matched_call"] and "No quarter end date" in snap["note"]


def test_derived_q4_eps_is_marked_as_an_estimate():
    fin = {"quarters": [{"period_end": "2025-12-31", "revenue": 1.0, "eps_diluted": 0.5}],
           "eps_estimated_ends": ["2025-12-31"]}
    rows = {r["key"]: r for r in snapshot(fin, "2025-12-31")["rows"]}
    assert rows["eps_diluted"]["estimated"] is True and rows["revenue"]["estimated"] is False


def test_roic_network_error_does_not_show_the_api_key():
    import pytest
    import requests

    from data_sources.roic import RoicClient

    class DownSession:
        def get(self, url, params=None, timeout=0):
            raise requests.ConnectionError(f"Max retries exceeded with url: {url}?apikey={params['apikey']}")

    with pytest.raises(RuntimeError) as err:
        RoicClient("SECRET-KEY", session=DownSession()).list_calls("NVDA", "Nasdaq")
    assert "SECRET-KEY" not in str(err.value)


def test_roic_rate_limit_gives_a_plain_message_and_stops_asking():
    import pytest

    from data_sources.roic import RoicClient

    class BusySession:
        calls = 0

        def get(self, url, params=None, timeout=0):
            BusySession.calls += 1
            return type("R", (), {"status_code": 429, "text": '{"error": "rate_limit_exceeded"}'})()

    with pytest.raises(RuntimeError) as err:
        RoicClient("KEY", session=BusySession()).list_calls("AAPL", "Nasdaq")
    assert "Wait a minute" in str(err.value) and "rate_limit" not in str(err.value)
    assert BusySession.calls == 1  # it does not go on to try the next exchange


def test_tags_that_disagree_are_never_blended():
    def q(year, vals):
        ends = [f"{year}-03-31", f"{year}-06-30", f"{year}-09-30"]
        starts = [f"{year}-01-01", f"{year}-04-01", f"{year}-07-01"]
        return [{"start": s, "end": e, "val": v, "filed": f"{year}-11-01"} for s, e, v in zip(starts, ends, vals)]

    def series(total, subset):
        return quarterly_series({"facts": {"us-gaap": {"Revenues": {"units": {"USD": total}},
                                                        "SalesRevenueNet": {"units": {"USD": subset}}}}},
                                ["Revenues", "SalesRevenueNet"])[1]

    # both tags report 2025 with different numbers, so the result must come from one tag only
    # (the one with more history), never 2024 from one and 2025 from the other
    assert list(series(q(2025, [100, 110, 120]), q(2024, [40, 45, 50]) + q(2025, [60, 65, 70])).values()) == \
        [40, 45, 50, 60, 65, 70]
    # a clean switch of tag (no quarter reported under both) still backfills the older years
    assert len(series(q(2025, [100, 110, 120]), q(2024, [80, 85, 90]))) == 6


def test_qa_split_ignores_the_operators_opening_mention():
    from agents.transcript_agent import TranscriptAgent

    text = ("Operator: Welcome. After the remarks there will be a question-and-answer session. "
            + "Revenue grew this quarter. " * 60
            + "We will now begin the question-and-answer session. Analyst: What about margins?")
    prepared, qa = TranscriptAgent._split(text, None)
    assert qa.startswith("We will now begin") and "Revenue grew" in prepared


def test_cut_off_reply_is_asked_again_with_more_room():
    from core.llm import LLM, Truncated

    class CutOffOnce(LLM):
        def _anthropic(self, system, prompt, max_tokens):
            self.rooms = getattr(self, "rooms", []) + [max_tokens]
            if len(self.rooms) == 1:
                raise Truncated()
            return '{"ok": true}'

    llm = CutOffOnce("anthropic", "fake-key")
    assert llm.json("system", "prompt", max_tokens=100) == {"ok": True} and llm.rooms == [100, 200]


def _quarters(vals, year=2025):
    """Four filed three-month facts for one year, in millions."""
    spans = [("01-01", "03-31"), ("04-01", "06-30"), ("07-01", "09-30"), ("10-01", "12-31")]
    return [{"start": f"{year}-{a}", "end": f"{year}-{b}", "val": v * 1e6, "filed": f"{year + 1}-02-01"} for (a, b), v in zip(spans, vals)]


def test_a_banks_total_revenue_beats_its_contract_revenue():
    """American Express and SoFi file both tags for the same quarters. The contract tag is only part of revenue."""
    from data_sources.sec_edgar import METRICS
    facts = {"facts": {"us-gaap": {
        "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": _quarters([10, 11, 12, 13])}},
        "RevenuesNetOfInterestExpense": {"units": {"USD": _quarters([100, 110, 120, 130])}},
    }}}
    tag, series = quarterly_series(facts, METRICS["revenue"])
    assert tag == "RevenuesNetOfInterestExpense" and series["2025-12-31"] == 130e6


def test_revenue_that_stopped_years_ago_is_left_out_not_shown_as_current():
    """A company that moved its revenue to a tag the app does not know keeps its current profit figures."""
    from agents.financials_agent import FinancialsAgent

    class OldRevenueSec(FakeSec):
        def company_facts(self, cik):
            return {"facts": {"us-gaap": {
                "Revenues": {"units": {"USD": _quarters([50, 51, 52, 53], year=2020)}},
                "NetIncomeLoss": {"units": {"USD": _quarters([5, 6, 7, 8])}},
            }}}

    fin = FinancialsAgent(None, sec=OldRevenueSec()).run({"ticker": "TEST"})["financials"]
    assert [q["period_end"] for q in fin["quarters"]][-1] == "2025-12-31" and "revenue" not in fin["xbrl_tags"]
    snap = snapshot(fin, "2025-12-31")
    rows = {r["key"]: r for r in snap["rows"]}
    assert snap["matched_call"] and rows["net_income"]["current"] == 8e6 and "revenue" not in rows


def test_roic_share_class_ticker_and_unknown_company():
    """The SEC's BRK-B is roic.ai's BRK.B, and a company roic.ai does not know gets a plain message, not raw JSON."""
    from data_sources.roic import RoicClient

    class Reply:
        status_code, text = 404, '{"error":{"code":"resource_missing"}}'

    class Session:
        asked = []

        def get(self, url, params=None, timeout=0):
            self.asked.append(params["identifier"])
            return Reply()

    try:
        RoicClient("k", Session()).latest_transcript("BRK-B", "NYSE")
        raise AssertionError("expected an error")
    except RuntimeError as e:
        assert "No earnings call was found for BRK-B" in str(e) and "resource_missing" not in str(e)
    assert Session.asked == ["NYSE:BRK.B", "NASDAQ:BRK.B"]


def test_credibility_score_is_worked_out_from_the_verdicts():
    """Supported counts 1, partially supported half, contradicted 0. Untested claims are left out, and the model's own number is ignored."""
    llm = FakeLLM()
    orig = llm.json
    reply = {"checks": [{"claim": "a", "verdict": "Supported"}, {"claim": "b", "verdict": "Supported"},
                        {"claim": "c", "verdict": "Supported"}, {"claim": "d", "verdict": "Partially supported"},
                        {"claim": "e", "verdict": "Contradicted"}, {"claim": "f", "verdict": "Non-GAAP"},
                        {"claim": "g", "verdict": "Unverifiable"}],
             "credibility_score": 99, "summary": "ok"}
    llm.json = lambda s, p, max_tokens=0: reply if "Fact-Check" in s else orig(s, p)
    final = list(Orchestrator(llm, FakeSec(), FakeRoic()).run("TEST"))[-1]
    assert final.data["context"]["factcheck"]["credibility_score"] == 70  # (3 + 0.5) / 5 tested


def test_fact_check_uses_its_own_model():
    """The Fact-Check Agent runs on the model it is given. The other agents never send it their work."""
    class Judge(FakeLLM):
        asked = []

        def json(self, system, prompt, max_tokens=0):
            self.asked.append(system.split(".")[0])
            return super().json(system, prompt, max_tokens)

    main = FakeLLM()
    orig = main.json
    main.json = lambda s, p, max_tokens=0: (_ for _ in ()).throw(AssertionError("fact-check went to the main model")) if "Fact-Check" in s else orig(s, p)
    final = list(Orchestrator(main, FakeSec(), FakeRoic(), factcheck_llm=Judge()).run("TEST"))[-1]
    assert final.data["ok"] and Judge.asked == ["You are the Fact-Check Agent in an earnings-call analysis pipeline"]


def test_claims_video_follows_the_verdicts():
    from ui.stories import claim_tips, claims, page
    msft = ([{"claim": "Revenue grew", "verdict": "Supported"}] * 9 + [{"claim": "Adjusted EPS", "verdict": "Non-GAAP"}] * 3
            + [{"claim": "Cloud revenue", "verdict": "Unverifiable"}] * 14
            + [{"claim": "Capex was $45.2B", "verdict": "Unverifiable", "filed_value": "$39.37B", "explanation": "Finance leases."}])
    s = claims(msft)
    assert [len(x["dots"]) for x in s] == [1, 2, 3, 3, 3]
    assert s[3]["big"]["text"] == "100" and "All 9 matched" in s[3]["say"]
    assert s[4]["card"]["hd"] == "Capex was $45.2B" and s[4]["dots"][1]["hi"] == 26
    assert sum(g["count"] for g in s[3]["dots"]) == 27
    mixed = claims([{"verdict": "Supported"}, {"verdict": "Partially supported"}, {"verdict": "Contradicted", "claim": "X"}])
    assert mixed[-2]["big"]["text"] == "50" and "1 matched, 1 partly matched and 1 did not" in mixed[-2]["say"]
    assert mixed[-1]["card"]["chip"] == "Contradicted"
    assert claims([]) == [] and page([], 2, 3) is None
    html = page(claims([{"verdict": "Contradicted", "claim": "<!--<script></script>", "filed_value": "1"}]), 2, 3)
    assert html.count("<script>") == 1 and html.count("</script>") == 1
    s = claims([{"verdict": "Supported"}, {"verdict": "Contradicted", "claim": "X"}, {"verdict": "Unverifiable"}])
    rows = [g for g in s[-1]["dots"] if 1 in g["ids"]]  # the picked claim sits in its own row only
    assert len(rows) == 1 and rows[0]["hi"] == 1 and rows[0]["label"] == "Contradicted"
    tips = claim_tips([{"claim": "X", "verdict": "Contradicted", "filed_value": None}, {"verdict": "made up"}])
    assert [(t["verdict"], t["cls"], t["filed"]) for t in tips] == [("Contradicted", "crit", "n/a"), ("Unverifiable", "", "n/a")]
    s = claims([{"verdict": "Non-GAAP"}, {"verdict": "Unverifiable"}, {"verdict": "made up"}])
    assert "no credibility score" in s[-1]["say"] and not any(x.get("big") for x in s)


def test_videos_for_the_other_tabs():
    from ui.stories import agents, landing, page, said, sounded, summary
    s = summary({"company": "TestCo", "fiscal_period": "Q4"}, {"signal": "Positive", "signal_reason": "Why.",
                                                                "tldr": ["a", "b"], "watch_next_quarter": ["c"]})
    assert s[0]["big"]["cls"] == "good" and "TestCo Q4 earnings call" in s[0]["say"] and len(s) == 3
    assert sum(g["count"] for g in landing({})[4]["dots"]) == 24 and page(landing({})).count('"n": 24') == 1
    assert summary({}, {}) == [] and said({"guidance": 3, "kpis": "x", "claims": None}) == []
    s = said({"guidance": [{"metric": "Revenue", "low": 172, "high": 178, "unit": "USD millions"}],
              "kpis": [{"name": "Customers", "value": 1200}], "claims": [{}, {}], "strategic_themes": ["not a row"]})
    assert [b["text"] for b in s[0]["bars"]] == ["1", "1", "2"] and s[1]["items"][0]["sub"] == "172 to 178 USD millions"
    assert len(s) == 3 and said({}) == []
    s = sounded({"prepared_score": 0.6, "qa_score": -0.2, "confidence_label": "Confident",
                 "themes": [{"theme": "Margins", "score": -0.3}, {"theme": "Demand", "score": 0.7}],
                 "red_flags": [{"flag": "Headwinds"}], "evasive_answers": []})
    prep, qa = s[0]["bars"]
    assert (prep["a"], prep["b"], prep["cls"]) == (0.5, 0.8, "acc") and (qa["a"], qa["b"], qa["cls"]) == (0.4, 0.5, "crit")
    assert [b["label"] for b in s[1]["bars"]] == ["Demand", "Margins"] and "1 warning sign and 0 answers" in s[2]["say"]
    state = {"Orchestrator": {"status": "done", "t": 0}, "Transcript Agent": {"status": "done", "t": 10, "msg": "Got it"},
             "Financials Agent": {"status": "done", "t": 20}, "Tone Agent": {"status": "error", "msg": "Broke"},
             "Report Agent": {"status": "done", "t": 80}}  # each t is how long that agent took
    s = agents(state, [["Transcript Agent", "Financials Agent"], ["Tone Agent"], ["Report Agent"]])
    assert "3 stages" in s[0]["say"] and "100 seconds" in s[0]["say"]
    assert [(b["label"], b["a"], b["b"]) for b in s[-1]["bars"]] == [
        ("Transcript", 0, .1), ("Financials", 0, .2), ("Tone", .2, .2), ("Report", .2, 1)]
    assert s[2]["bars"][-1]["cls"] == "crit" and agents({}, []) == []
