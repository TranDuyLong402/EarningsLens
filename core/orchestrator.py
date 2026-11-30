"""Orchestrator: coordinates the agents.

Responsibilities
  * pre-flight: validate the ticker against SEC's company list
  * run agents in dependency stages, in parallel within a stage
  * hand each agent ONLY the context keys it declares in `reads`
  * merge each agent's output back into shared context under its `writes` keys
  * isolate failures: a non-critical agent failing degrades the report instead of killing the run
  * stream progress events to the UI as they happen
"""
from __future__ import annotations

import os
import queue
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from agents import (FactCheckAgent, FinancialsAgent, GuidanceAgent, ReportAgent,
                    ToneAgent, TranscriptAgent)


@dataclass
class Event:
    kind: str            # start | log | done | error | skipped | finished
    agent: str
    message: str = ""
    elapsed: float = 0.0
    data: dict = field(default_factory=dict)


def build_pipeline(llm, sec, roic=None, factcheck_llm=None):
    """Stages run in order, and agents inside a stage run in parallel. factcheck_llm, if given, is the model the
    Fact-Check Agent uses in place of llm."""
    return [
        [TranscriptAgent(llm, roic=roic), FinancialsAgent(llm, sec=sec)],
        [GuidanceAgent(llm), ToneAgent(llm)],
        [FactCheckAgent(factcheck_llm or llm)],
        [ReportAgent(llm)],
    ]


class Orchestrator:
    name = "Orchestrator"

    def __init__(self, llm, sec, roic=None, stages=None, factcheck_llm=None):
        self.sec = sec
        self.stages = stages or build_pipeline(llm, sec, roic, factcheck_llm)

    @property
    def agents(self):
        return [a for stage in self.stages for a in stage]

    def run(self, ticker: str, uploaded_transcript: str | None = None, period_end_override: str | None = None,
            which_call: int = 0):
        ctx: dict = {"ticker": ticker.upper().strip(), "uploaded_transcript": uploaded_transcript,
                     "period_end_override": period_end_override, "which_call": which_call}
        t0 = time.time()
        yield Event("start", self.name, f"Validating {ctx['ticker']} against SEC company list")
        try:
            info = self.sec.lookup(ctx["ticker"])
        except Exception as e:
            yield Event("error", self.name, str(e), data=error_details(e))
            yield Event("finished", self.name, "Stopped", time.time() - t0, {"context": ctx, "ok": False})
            return
        ctx["company_info"] = info
        ctx["exchange"] = info.get("exchange")
        yield Event("done", self.name, f"{info['name']} · {info.get('exchange') or ''} · SEC company number {info['cik']}", time.time() - t0)

        failed: set[str] = set()
        for stage in self.stages:
            runnable = []
            for agent in stage:
                missing = [k for k in agent.requires if ctx.get(k) is None]
                if missing:
                    failed.add(agent.name)
                    yield Event("skipped", agent.name, f"Skipped because upstream input is missing: {', '.join(missing)}")
                else:
                    runnable.append(agent)

            events: queue.Queue = queue.Queue()
            with ThreadPoolExecutor(max_workers=len(runnable) or 1) as pool:
                futures = {}
                for agent in runnable:
                    agent.set_logger(lambda m, a=agent: events.put(Event("log", a.name, m)))
                    inputs = {k: ctx.get(k) for k in agent.reads}
                    inputs.update({k: ctx.get(k) for k in ("company_info", "period_end_override")})
                    events.put(Event("start", agent.name, agent.role))
                    futures[pool.submit(_timed, agent.run, inputs)] = agent

                pending = set(futures)
                while pending or not events.empty():
                    try:
                        yield events.get(timeout=0.15)
                        continue
                    except queue.Empty:
                        pass
                    for f in [f for f in pending if f.done()]:
                        pending.discard(f)
                        agent = futures[f]
                        try:
                            result, secs = f.result()
                            for k in agent.writes:
                                if k in result:
                                    ctx[k] = result[k]
                            events.put(Event("done", agent.name, "Complete", secs))
                        except Exception as e:  # isolate the failure
                            failed.add(agent.name)
                            events.put(Event("error", agent.name, _clean(e), data=error_details(e)))
                            if agent.critical:
                                ctx["_fatal"] = f"{agent.name}: {_clean(e)}"

            if ctx.get("_fatal"):
                yield Event("finished", self.name, ctx["_fatal"], time.time() - t0, {"context": ctx, "ok": False})
                return

        ok = ctx.get("report") is not None
        yield Event("finished", self.name, "Pipeline complete" if ok else "Finished with errors",
                    time.time() - t0, {"context": ctx, "ok": ok, "failed": sorted(failed)})



def _timed(fn, inputs):
    t = time.time()
    return fn(inputs), time.time() - t


def error_details(e: Exception) -> dict:
    """The kind of error and the line of code it came from, for the error report the app shows."""
    tb = traceback.extract_tb(e.__traceback__)
    return {"type": type(e).__name__, "where": f"{os.path.basename(tb[-1].filename)} line {tb[-1].lineno}" if tb else ""}


def _clean(e: Exception) -> str:
    s = str(e) or e.__class__.__name__
    return s if len(s) < 400 else s[:400] + "…"
