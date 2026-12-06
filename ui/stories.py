"""A short animated walkthrough at the top of each result tab, built from this run's own output.

Python works out each tab's steps from what the agents returned, so they can be tested. The page in the iframe only
animates them. After a run the Summary walkthrough plays first, and each one that finishes on its own opens the next tab,
whose walkthrough then starts. Pausing, clicking a step or changing tab by hand stops that.

A step is a dict: "id" (which kind of step, for the demo teleprompter), "say" (the narration) plus at most one picture on the right ("dots", "bars" or "items") and at most
one on the left under the narration ("big" or "card").
"""
from __future__ import annotations

import json
import random

TESTED = ("Supported", "Partially supported", "Contradicted")
COLOUR = {"Supported": "good", "Partially supported": "warn", "Contradicted": "crit"}
SIGNAL = {"Positive": "good", "Mixed": "warn", "Negative": "crit"}


def _n(k: int, word: str) -> str:
    return f"{k} {word}" + ("" if k == 1 else "s")


def _join(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _rows(xs) -> list[dict]:  # the model sometimes sends something that is not a row, so keep only real rows
    return [x for x in xs if isinstance(x, dict)] if isinstance(xs, list) else []


def _signed(label: str, v: float) -> dict:
    """A bar for a score from -1 to +1, drawn from the centre line: blue above zero and red below, as in the app's charts."""
    v = max(-1.0, min(1.0, v))
    return {"label": label, "a": min(.5, .5 + v / 2), "b": max(.5, .5 + v / 2), "cls": "acc" if v >= 0 else "crit",
            "text": f"{v:+.2f}"}


# ---------------------------------------------------------------- Summary
def summary(t: dict, rep: dict) -> list[dict]:
    sig = rep.get("signal")
    if sig not in SIGNAL:
        return []
    who = " ".join(str(x) for x in (t.get("company"), t.get("fiscal_period")) if x)
    steps = [{"id": "summary.signal", "say": f"Six agents read the {who + ' ' if who else ''}earnings call. The overall signal is {sig.lower()}.",
              "big": {"text": sig, "cls": SIGNAL[sig], "cap": "overall signal", "note": str(rep.get("signal_reason") or "")}}]
    tldr = [str(x) for x in rep.get("tldr") or []][:4]
    if tldr:
        steps.append({"id": "summary.points", "say": "What matters most from this call.", "items": [{"t": x} for x in tldr]})
    watch = [str(x) for x in rep.get("watch_next_quarter") or []][:4]
    if watch:
        steps.append({"id": "summary.watch", "say": "And what to watch next quarter.", "items": [{"t": x} for x in watch]})
    return steps


# ---------------------------------------------------------------- What they said
def said(g: dict) -> list[dict]:
    gl, kpis, claims, themes = (_rows(g.get(k)) for k in ("guidance", "kpis", "claims", "strategic_themes"))
    if not (gl or kpis or claims):
        return []
    counts = (("Forecasts", len(gl)), ("Business numbers", len(kpis)), ("Checkable claims", len(claims)))
    top = max(k for _, k in counts)
    steps = [{"id": "said.counts", "say": f"Management gave {_n(len(gl), 'forecast')} and {_n(len(kpis), 'business number')}, "
                     f"and made {_n(len(claims), 'claim')} the app could check.",
              "bars": [{"label": lab, "a": 0, "b": k / top, "cls": "acc", "text": str(k)} for lab, k in counts]}]
    if gl:
        def target(x):
            lo, hi = _num(x.get("low")), _num(x.get("high"))
            if lo is None and hi is None:
                return "no number given"
            rng = f"{lo:,.10g}" if hi in (None, lo) else (f"{hi:,.10g}" if lo is None else f"{lo:,.10g} to {hi:,.10g}")
            return f"{rng} {x.get('unit') or ''}".strip()
        steps.append({"id": "said.forecasts", "say": "Their forecasts for the quarters ahead.",
                      "items": [{"t": " · ".join(str(v) for v in (x.get("metric"), x.get("period")) if v), "sub": target(x),
                                 "q": str(x.get("quote") or "")} for x in gl[:3]]})
    if kpis:
        steps.append({"id": "said.kpis", "say": "The business numbers they reported.",
                      "items": [{"t": str(x.get("name") or ""),
                                 "sub": " · ".join(str(v) for v in (x.get("value"), x.get("change")) if v not in (None, "")),
                                 "q": str(x.get("quote") or "")} for x in kpis[:3]]})
    if themes:
        steps.append({"id": "said.themes", "say": "And the themes they kept coming back to.",
                      "items": [{"t": str(x.get("theme") or ""), "sub": str(x.get("detail") or "")} for x in themes[:4]]})
    return steps


# ---------------------------------------------------------------- Was it true
def _verdicts(checks: list[dict]) -> list[str]:  # a label the model made up counts as Unverifiable
    return [c.get("verdict") if c.get("verdict") in (*TESTED, "Non-GAAP") else "Unverifiable" for c in checks]


def claim_tips(checks: list[dict]) -> list[dict]:
    """What hovering over a claim's dot shows, in the same order as the dots."""
    return [{"claim": str(c.get("claim") or ""), "verdict": v, "cls": COLOUR.get(v, ""),
             "filed": str(c.get("filed_value") or "n/a"), "why": str(c.get("explanation") or "")}
            for c, v in zip(checks, _verdicts(checks))]


def claims(checks: list[dict]) -> list[dict]:
    """One dot per claim (ids are positions in checks), sorted down to the credibility score."""
    v = _verdicts(checks)
    if not v:
        return []
    ids = list(range(len(v)))
    of = lambda *k: [i for i in ids if v[i] in k]  # noqa: E731
    ng, unv, tested = of("Non-GAAP"), of("Unverifiable"), of(*TESTED)
    sup, par, con = (len(of(k)) for k in TESTED)
    score = round(100 * (sup + par / 2) / len(tested)) if tested else None
    group = lambda label, members, **kw: {"label": label, "count": len(members), "ids": members, **kw}  # noqa: E731
    aside = [group("Unverifiable", unv, dim=True)] * bool(unv) + [group("Non-GAAP", ng, dim=True)] * bool(ng)

    mixed = ids[:]
    random.Random(7).shuffle(mixed)  # the first view looks like a real mix, the same one every time
    steps = [{"id": "claims.all", "say": f"On this call, EarningsLens pulled out {_n(len(v), 'claim')} it could check.",
              "dots": [group("All claims", mixed)]}]
    if ng:
        steps.append({"id": "claims.nongaap", "say": f"{len(ng)} used adjusted, non-GAAP figures. The SEC filings have no line to compare "
                             f"{'it' if len(ng) == 1 else 'them'} with.",
                      "dots": [group("Still to check", of(*TESTED, "Unverifiable")), group("Non-GAAP", ng, dim=True)]})
    if unv:
        steps.append({"id": "claims.unverifiable", "say": f"{len(unv)}{' more' if ng else ''} can't be settled by the filed numbers, such as a figure "
                             "the filings don't break out or a quarter not filed yet.",
                      "dots": [group("Tested against SEC filings", tested)] + aside})
    by_verdict = [group(k, of(k), cls=COLOUR[k]) for k in TESTED if of(k)]
    if tested:
        if sup == len(tested):
            held = "It matched." if sup == 1 else f"All {sup} matched."
        else:
            held = _join([f"{k} {w}" for k, w in ((sup, "matched"), (par, "partly matched"), (con, "did not")) if k]) + "."
        steps.append({"id": "claims.score", "say": f"That leaves {_n(len(tested), 'claim')} tested against filed numbers. {held} "
                             f"Credibility: {score}.", "dots": by_verdict + aside,
                      "big": {"text": str(score), "cls": "good" if score >= 80 else "warn" if score >= 50 else "crit",
                              "cap": "credibility out of 100"}})
    else:
        steps.append({"id": "claims.none", "say": "None could be tested against a filed number, so there is no credibility score.",
                      "dots": [group("Tested against SEC filings", [])] + aside})

    # the claim worth a closer look: one the filings contradict, else one they only partly back, else one the filings
    # could not settle even with a filed number beside it
    pick = next((i for k in ("Contradicted", "Partially supported") for i in of(k)), None)
    if pick is None:
        pick = next((i for i in unv if checks[i].get("filed_value")), None)
    if pick is not None:
        c = checks[pick]
        says = {"Contradicted": "One claim the filings contradict.",
                "Partially supported": "One claim the filings only partly back."}.get(
            v[pick], "One claim the filings could not settle, even with a filed number beside it.")
        groups = [dict(g, ids=[pick] + [i for i in g["ids"] if i != pick], hi=pick) if pick in g["ids"]
                  else dict(g, dim=True) for g in steps[-1]["dots"]]
        steps.append({"id": "claims.pick", "say": says, "dots": groups,
                      "card": {"hd": str(c.get("claim") or ""), "chip": v[pick], "cls": COLOUR.get(v[pick], ""),
                               "rows": [["Filed", str(c.get("filed_value") or "n/a")]], "why": str(c.get("explanation") or "")}})
    return steps


# ---------------------------------------------------------------- How they sounded
def sounded(tone: dict) -> list[dict]:
    steps = []
    ps, qs, word = _num(tone.get("prepared_score")), _num(tone.get("qa_score")), tone.get("confidence_label")
    if ps is not None and qs is not None:
        steps.append({"id": "tone.sentiment", "say": f"Sentiment was {ps:+.2f} in the prepared remarks and {qs:+.2f} under analyst questions, "
                             "on a scale from -1 to +1.", "axis": True,
                      "bars": [_signed("Prepared remarks", ps), _signed("Analyst Q&A", qs)],
                      **({"big": {"text": str(word), "cap": "how confident they sounded"}} if word else {})})
    lex = tone.get("lexicon") or {}
    try:
        words = [(f"{kind}, {part}", float(lex[k][key]), cls) for kind, key, cls in
                 (("Hedging", "hedge_per_k", "warn"), ("Confident", "confident_per_k", "acc"))
                 for part, k in (("prepared", "prepared"), ("Q&A", "qa"))]
    except (KeyError, TypeError, ValueError):
        words = []
    top = max((x for _, x, _ in words), default=0)
    if top > 0:
        steps.append({"id": "tone.words", "say": "Hedging words such as \"might\" and \"uncertain\" against confident ones, per 1,000 words.",
                      "bars": [{"label": lab, "a": 0, "b": x / top, "cls": cls, "text": f"{x:.1f}"} for lab, x, cls in words]})
    themes = sorted(({"t": str(x.get("theme") or ""), "s": _num(x.get("score"))} for x in _rows(tone.get("themes"))),
                    key=lambda x: -(x["s"] or 0))
    themes = [x for x in themes if x["s"] is not None][:6]
    if themes:
        steps.append({"id": "tone.themes", "say": "How they sounded on each theme.", "axis": True,
                      "bars": [_signed(x["t"], x["s"]) for x in themes]})
    red, ev = _rows(tone.get("red_flags")), _rows(tone.get("evasive_answers"))
    if red or ev:
        steps.append({"id": "tone.flags", "say": f"The agent flagged {_n(len(red), 'warning sign')} and {_n(len(ev), 'answer')} "
                             "that dodged the question.",
                      "items": ([{"t": str(x.get("flag") or ""), "q": str(x.get("quote") or ""), "cls": "crit"} for x in red]
                                + [{"t": " · ".join(str(v) for v in (x.get("topic"), x.get("analyst")) if v),
                                    "sub": str(x.get("why") or ""), "q": str(x.get("quote") or ""), "cls": "warn"}
                                   for x in ev])[:4]})
    green = _rows(tone.get("green_flags"))
    if green:
        steps.append({"id": "tone.good", "say": f"And {_n(len(green), 'good sign')}.",
                      "items": [{"t": str(x.get("flag") or ""), "q": str(x.get("quote") or ""), "cls": "good"}
                                for x in green[:4]]})
    return steps


# ---------------------------------------------------------------- How the agents worked
def agents(state: dict, stages: list[list[str]]) -> list[dict]:
    """A timeline that grows one stage at a time. An agent's t is how long it took, and a stage starts when the slowest
    agent of the stage before it finished (after the Orchestrator's check of the ticker)."""
    secs = lambda s: float(s["t"]) if isinstance(s.get("t"), (int, float)) else 0.0  # noqa: E731
    ran = [r for r in ([(nm, state[nm]) for nm in stage if isinstance(state.get(nm), dict)] for stage in stages) if r]
    start = secs(state.get("Orchestrator") or {})
    total = start + sum(max(secs(s) for _, s in r) for r in ran)
    if not total:
        return []
    steps, bars = [], []
    for i, r in enumerate(ran, 1):
        long = max(secs(s) for _, s in r)
        for nm, s in r:
            ok = s.get("status") == "done"
            bars.append({"label": nm.replace(" Agent", ""), "a": start / total, "b": (start + secs(s)) / total,
                         "cls": "acc" if ok else "crit", "text": f"{secs(s):.0f}s" if ok else str(s.get("status", ""))})
        names = _join([nm.replace(" Agent", "") for nm, _ in r])
        steps.append({"id": f"agents.stage{i}", "say": f"Stage {i}: {names} {'ran side by side' if len(r) > 1 else 'ran'}, taking {_n(round(long), 'second')}.",
                      "bars": list(bars),
                      "card": {"hd": f"Stage {i}", "rows": [[nm.replace(" Agent", ""), str(s.get("msg") or "")] for nm, s in r]}})
        start += long
    steps.insert(0, {"id": "agents.total", "say": f"Six agents in {len(ran)} stages took the call from ticker to brief in {_n(round(total), 'second')}.",
                     "big": {"text": f"{total:.0f}s", "cap": "for the whole run"}, "bars": []})
    return steps


# ---------------------------------------------------------------- the landing page
def landing(about: dict) -> list[dict]:
    """How the app works, shown before any run. about is each agent's one-line job (ABOUT in app.py). The claim counts
    are from a real Microsoft run (Dec 6 2026): 24 claims, 8 Supported, 13 Unverifiable, 3 Non-GAAP. The text gives no
    counts, because the claim count changes a little from run to run and would clash with the results tabs."""
    job = lambda nm: {"t": nm, "sub": about.get(nm, "")}  # noqa: E731
    group = lambda label, ids, **kw: {"label": label, "count": len(ids), "ids": ids, **kw}  # noqa: E731
    mixed = list(range(24))
    random.Random(7).shuffle(mixed)
    return [
        {"id": "landing.1", "say": "Type a company. EarningsLens reads its latest earnings call and checks what management said "
                "against what the company filed with the SEC.", "big": {"text": "6", "cap": "AI agents, each with one job"}},
        {"id": "landing.2", "say": "First, two agents work side by side. One fetches the call, the other pulls the filed results.",
         "items": [job("Transcript Agent"), job("Financials Agent")]},
        {"id": "landing.3", "say": "Then two more read the call. One pulls out every forecast and claim, the other listens to how "
                "management sounds.", "items": [job("Guidance & KPI Agent"), job("Tone Agent")]},
        {"id": "landing.4", "say": "The Fact-Check Agent takes every claim management made and tests it against the filings.", "dots": [group("Claims", mixed)]},
        {"id": "landing.5", "say": "Only claims with a filed number to check count toward the score. Adjusted figures and numbers "
                "the filings don't break out are set aside.",
         "dots": [group("Supported", list(range(8)), cls="good"), group("Unverifiable", list(range(8, 21)), dim=True),
                  group("Non-GAAP", list(range(21, 24)), dim=True)],
         "big": {"text": "100", "cls": "good", "cap": "credibility out of 100"}},
        {"id": "landing.6", "say": "The Report Agent writes the brief. You get five tabs, each with a walkthrough like this one. "
                "Try it with a ticker above.",
         "items": [{"t": "Summary", "sub": "The signal and the key points"},
                   {"t": "What they said", "sub": "Forecasts and business numbers, in their own words"},
                   {"t": "Was it true", "sub": "Every claim against the SEC numbers"},
                   {"t": "How they sounded", "sub": "Confidence, hedging and dodged questions"},
                   {"t": "How the agents worked", "sub": "The run, stage by stage"}]},
    ]


# ---------------------------------------------------------------- the page
def page(steps: list[dict], tab: int = -1, nxt: int = -1, tips: list[dict] | None = None) -> str | None:
    """The player. tab is the result tab it sits in (-1 for the landing page), nxt the tab to open when it ends (-1 for
    none), tips what hovering over each dot shows (from claim_tips)."""
    if not steps:
        return None
    n = 1 + max((i for s in steps for g in s.get("dots", []) for i in g["ids"]), default=-1)  # how many dots it draws
    data = json.dumps({"steps": steps, "tab": tab, "next": nxt, "n": n, "tips": tips or []})
    return PAGE.replace("__DATA__", data.replace("<", "\\u003c"))  # model text cannot end or derail the script


PAGE = """<!DOCTYPE html><html><head><meta charset="utf-8">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Source+Sans+3:wght@400;600;700;800&display=swap">
<style>
:root{--ink:#14213d;--ink2:#4a5568;--ink3:#8a94a6;--line:#e6e9ef;--soft:#f6f8fb;--dot:#c9cfd9;--accent:#257de0;
  --good:#0aac23;--warn:#fbb315;--warnt:#b98100;--crit:#dc3c3d}
*{box-sizing:border-box}
html,body{overflow:hidden}
body{margin:0;background:#fff;color:var(--ink);font:16px/1.5 "Source Sans 3","Source Sans Pro",-apple-system,"Segoe UI",sans-serif}
.wrap{display:grid;grid-template-columns:minmax(0,5fr) minmax(0,7fr);gap:40px;padding:6px 2px 10px;transform-origin:0 0}
.left{display:flex;flex-direction:column;gap:18px;min-height:430px}
.say{margin:0;font-size:27px;line-height:1.2;font-weight:700;letter-spacing:-.01em;text-wrap:balance;min-height:98px}
.say span{opacity:0;transition:opacity .4s}.say span.on{opacity:1}
.slot{position:relative;flex:1}.slot>*{position:absolute;left:0;top:0;right:0;opacity:0;transition:opacity .6s}.slot>.on{opacity:1}
.big .v{font-size:84px;font-weight:800;line-height:1;font-variant-numeric:tabular-nums}
.big .v.word{font-size:52px}
.good{--c:var(--good)}.warn{--c:var(--warnt)}.crit{--c:var(--crit)}.acc{--c:var(--accent)}
.big .v.good,.big .v.warn,.big .v.crit{color:var(--c)}
.cap{font-size:15px;font-weight:600;color:var(--ink2)}
.note{margin:10px 0 0;font-size:15px;color:var(--ink2);display:-webkit-box;-webkit-line-clamp:4;-webkit-box-orient:vertical;overflow:hidden}
.card{border:1px solid var(--line);border-radius:12px;padding:14px 16px;box-shadow:0 8px 22px rgb(20 33 61/.08)}
.card .hd{font-size:16px;font-weight:700;margin-bottom:6px}
.chip{display:inline-block;font-size:13px;font-weight:700;padding:1px 9px;border-radius:999px;background:var(--soft);
  color:var(--c,var(--ink2));border:1px solid var(--line);margin-bottom:8px}.chip[hidden]{display:none}
.card .row{font-size:15px}.card .row b{font-variant-numeric:tabular-nums}
.card p{margin:6px 0 0;font-size:14.5px;color:var(--ink2)}
.ctl{display:flex;gap:8px;flex-wrap:wrap}
button{font:inherit;font-size:15px;font-weight:600;height:40px;min-width:40px;padding:0 16px;border-radius:999px;
  border:1px solid var(--line);background:var(--soft);color:var(--ink);cursor:pointer}
button.n{padding:0;width:40px}button.done{background:var(--ink);color:#fff;border-color:var(--ink)}
button:focus-visible{outline:3px solid var(--accent);outline-offset:2px}
.right{position:relative;margin-top:8px}
.field{position:relative;transition:opacity .5s}
.dot{position:absolute;left:0;top:0;border-radius:50%;background:var(--dot);
  transition:transform .9s cubic-bezier(.6,.05,.25,1),background-color .6s,opacity .6s,box-shadow .5s}
.dot.good,.dot.warn,.dot.crit{background:var(--c)}.dot.warn{--c:var(--warn)}
.dot.hi{box-shadow:0 0 0 6px rgb(37 125 224/.28)}
.dim{opacity:.3}
.lab{position:absolute;left:0;top:0;font-size:16px;font-weight:600;color:var(--ink2);white-space:nowrap;
  transition:transform .9s cubic-bezier(.6,.05,.25,1),opacity .6s}
.lab b{color:var(--ink);font-weight:800}.lab.out{opacity:0}
.pane{display:flex;flex-direction:column;gap:14px}
.bar{display:grid;grid-template-columns:150px minmax(0,1fr) 56px;gap:12px;align-items:center}
.bl{font-size:15px;font-weight:600;color:var(--ink2);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tr{position:relative;height:26px;border-radius:6px;background:var(--soft)}
.pane.axis .tr::after{content:"";position:absolute;left:50%;top:-4px;bottom:-4px;border-left:1px solid var(--ink3)}
.fill{position:absolute;top:0;bottom:0;border-radius:6px;background:var(--c,var(--accent));
  transition:left .9s cubic-bezier(.6,.05,.25,1),width .9s cubic-bezier(.6,.05,.25,1)}
.fill.warn{--c:var(--warn)}
.bt{font-size:15px;font-weight:700;font-variant-numeric:tabular-nums}
.item{border:1px solid var(--line);border-left:4px solid var(--c,var(--accent));border-radius:10px;padding:10px 14px;
  opacity:0;transform:translateY(10px);transition:opacity .5s,transform .5s}
.item.on{opacity:1;transform:none}
.item .t{font-weight:700}.item .sub{font-size:14.5px;color:var(--ink2)}
.item .q{font-size:14.5px;color:var(--ink2);font-style:italic;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.tip{position:fixed;z-index:5;max-width:300px;background:#fff;border:1px solid var(--line);border-radius:10px;
  padding:10px 12px;box-shadow:0 8px 22px rgb(20 33 61/.16);pointer-events:none;font-size:14px;line-height:1.4}
.tip[hidden]{display:none}.tip .hd{font-weight:700;margin-bottom:6px}.tip .chip{margin-bottom:4px}
.tip p{margin:4px 0 0;color:var(--ink2);display:-webkit-box;-webkit-line-clamp:5;-webkit-box-orient:vertical;overflow:hidden}
@media (max-width:700px){.wrap{grid-template-columns:minmax(0,1fr);gap:16px}.left{min-height:0}.say{font-size:22px;min-height:0}
  .slot{min-height:200px}.slot:not(:has(.on)){min-height:0}.bar{grid-template-columns:96px minmax(0,1fr) 48px}}
@media (prefers-reduced-motion:reduce){.dot,.lab,.say span,.slot>*,.fill,.item{transition:none}}
</style></head><body>
<div class="wrap" id="wrap">
  <div class="left">
    <p class="say" id="say" aria-live="polite"></p>
    <div class="slot">
      <div class="big" id="big"><div class="v" id="bigv"></div><div class="cap" id="bigc"></div><p class="note" id="bign"></p></div>
      <div class="card" id="card"><div class="hd" id="hd"></div><span class="chip" id="chip"></span><div id="rows"></div><p id="why"></p></div>
    </div>
    <div class="ctl" id="ctl"><button id="play" type="button">Play</button></div>
  </div>
  <div class="right"><div class="field" id="field"></div><div class="pane" id="pane"></div></div>
</div>
<div class="tip" id="tip" hidden></div>
<script>
{
  const D = __DATA__, HOLD = 6000, LAST = D.steps.length - 1;
  const $ = id => document.getElementById(id);
  const field = $("field"), pane = $("pane"), say = $("say"), play = $("play");
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls;
    if (text != null) e.textContent = text; return e; };
  const later = f => requestAnimationFrame(() => requestAnimationFrame(f));  // after the browser has drawn the start state
  const size = D.n <= 30 ? [38, 50] : D.n <= 80 ? [24, 32] : [14, 19];
  const dots = Array.from({length: D.n}, (_, i) => { const d = el("div", "dot"); d.style.width = d.style.height = size[0] + "px";
    d.dataset.i = i; field.appendChild(d); return d; });
  const labs = D.n ? [0, 1, 2, 3, 4].map(() => { const l = el("div", "lab out"); field.appendChild(l); return l; }) : [];
  const nums = D.steps.map((s, i) => { const b = el("button", "n", i + 1); b.type = "button"; b.setAttribute("aria-label", "Step " + (i + 1));
    b.onclick = () => { byHand = true; show(i); stop(); }; $("ctl").appendChild(b); return b; });
  let cur = 0, timer = null, bars = {}, byHand = false, visible = false, started = false, measuring = false;
  // each step shown tells any open teleprompter window (same site, see app.py) which line to show
  const chan = "BroadcastChannel" in window ? new BroadcastChannel("earningslens-demo") : null;
  // when recording a demo, the teleprompter answers each step with how long its line takes to say, and the step holds
  // that long. It also brings in a drawn pointer for the moments a visitor would use the mouse.
  if (chan) chan.onmessage = e => {
    const m = e.data || {};
    if (!m.re || m.re !== D.steps[cur].id || !timer) return;
    clearTimeout(timer); timer = setTimeout(tick, m.hold);
    if (m.re === "landing.6") search();
    if (m.re === "claims.pick") pointAt();
  };
  const wait = ms => new Promise(r => setTimeout(r, ms));
  function pointer(doc, x, y) {  // a drawn mouse pointer that glides to an element
    const p = doc.createElement("div");
    p.style.cssText = `position:fixed;left:${x}px;top:${y}px;z-index:99999;pointer-events:none;`
                    + "transition:left 1s ease-in-out,top 1s ease-in-out,transform .15s";
    p.innerHTML = '<svg width="24" height="34" viewBox="0 0 17 25"><path d="M1 1v20l5-5 4 8 3-1.5-4-8h7z" fill="#14213d" '
                + 'stroke="#fff" stroke-width="1.5" stroke-linejoin="round"/></svg>';
    doc.body.appendChild(p);
    return {to: async el => { await wait(60); const b = el.getBoundingClientRect();
                              p.style.left = b.left + b.width / 2 + "px"; p.style.top = b.top + b.height / 2 + "px"; await wait(1100); },
            press: async () => { p.style.transform = "scale(.8)"; await wait(160); p.style.transform = ""; },
            fade: () => { p.style.transition += ",opacity .4s .5s"; p.style.opacity = 0; }};
  }
  let searched = false;
  async function search() {  // on the landing page: type the company, pick it and start the run, as a visitor would
    if (searched) return;
    searched = true;
    try {
      const W = window.parent, pd = W.document, f = window.frameElement.getBoundingClientRect();
      const box = [...pd.querySelectorAll('[data-testid="stSelectbox"]')].find(b => b.textContent.includes("Ticker or company"));
      const go = [...pd.querySelectorAll("button")].find(b => b.textContent.includes("Analyze call"));
      const input = box && box.querySelector("input");
      if (!input || !go) return;
      const p = pointer(pd, f.left + f.width * .6, f.top + f.height * .5);
      await p.to(input); await p.press(); input.focus();
      const set = Object.getOwnPropertyDescriptor(W.HTMLInputElement.prototype, "value").set;  // so React sees the typing
      for (const ch of "microsoft") { set.call(input, input.value + ch); input.dispatchEvent(new W.Event("input", {bubbles: true})); await wait(150); }
      await wait(900);
      input.dispatchEvent(new W.KeyboardEvent("keydown", {key: "Enter", code: "Enter", keyCode: 13, bubbles: true}));
      await wait(900); await p.to(go); await p.press();
      p.fade();  // the run replaces this page and its timers, so the pointer fades out by itself
      go.click();
    } catch (e) {}
  }
  let pointed = false;
  async function pointAt() {  // on Was it true: rest the pointer on the picked claim, so its details show
    const d = field.querySelector(".dot.hi");
    if (!d || pointed) return;
    pointed = true;
    await wait(1200);  // the dots are still moving into place
    const p = pointer(document, innerWidth * .9, innerHeight * .9);
    await p.to(d);
    const b = d.getBoundingClientRect();
    d.dispatchEvent(new MouseEvent("mousemove", {bubbles: true, clientX: b.left + b.width / 2, clientY: b.top + b.height / 2}));
  }

  function showDots(groups) {
    const pitch = size[1], cols = Math.max(1, Math.floor((field.clientWidth + pitch - size[0]) / pitch));
    let y = 0;
    labs.forEach(l => l.className = "lab out");
    groups.forEach((g, gi) => {
      const l = labs[gi]; l.textContent = g.label + " · "; l.appendChild(el("b", "", g.count));
      l.style.transform = `translateY(${y}px)`; l.className = "lab" + (g.dim ? " dim" : "");
      y += 30;
      g.ids.forEach((id, k) => {
        dots[id].style.transform = `translate(${(k % cols) * pitch}px,${y + Math.floor(k / cols) * pitch}px)`;
        dots[id].className = "dot" + (g.cls ? " " + g.cls : "") + ((g.dim || g.hi !== undefined) && id !== g.hi ? " dim" : "")
                           + (g.hi === id ? " hi" : "");
      });
      y += Math.max(1, Math.ceil(g.ids.length / cols)) * pitch + 20;
    });
    field.style.height = y + "px";
  }
  function showBars(list, axis) {  // a bar keeps its row between steps, so it moves from where it was
    pane.className = "pane" + (axis ? " axis" : "");
    const key = (b, i) => i + ":" + b.label;  // two bars may share a name, so the position is part of the key
    const keep = new Set(list.map(key));
    for (const k in bars) if (!keep.has(k)) { bars[k].remove(); delete bars[k]; }
    list.forEach((b, i) => {
      let r = bars[key(b, i)];
      if (!r) {
        r = el("div", "bar"); r.append(el("div", "bl", b.label)); const tr = el("div", "tr"); const f = el("div", "fill");
        f.style.left = (axis ? 50 : b.a * 100) + "%"; f.style.width = "0%"; tr.append(f); r.append(tr, el("div", "bt"));
        f.style.transitionDelay = i * 120 + "ms"; bars[key(b, i)] = r;
      }
      pane.append(r);
      r.querySelector(".bt").textContent = b.text || "";
      const f = r.querySelector(".fill"); f.className = "fill " + (b.cls || "");
      later(() => { f.style.left = b.a * 100 + "%"; f.style.width = Math.max(.6, (b.b - b.a) * 100) + "%"; });
    });
  }
  function showItems(list) {
    pane.className = "pane";
    list.forEach((it, i) => {
      const c = el("div", "item " + (it.cls || ""));
      if (it.t) c.append(el("div", "t", it.t));
      if (it.sub) c.append(el("div", "sub", it.sub));
      if (it.q) c.append(el("div", "q", "\\u201c" + it.q + "\\u201d"));
      c.style.transitionDelay = 300 + i * 250 + "ms"; pane.append(c); later(() => c.classList.add("on"));
    });
  }
  function show(n) {
    cur = n;
    const s = D.steps[n];
    say.textContent = "";
    s.say.split(" ").forEach((w, i) => { const sp = el("span", "", w + " "); sp.style.transitionDelay = i * 55 + "ms"; say.appendChild(sp); });
    later(() => say.querySelectorAll("span").forEach(x => x.classList.add("on")));
    if (s.dots) showDots(s.dots); else field.style.height = "0px";  // so a list after the dots starts at the top
    field.style.opacity = s.dots ? 1 : 0;
    if (!s.bars) { pane.textContent = ""; bars = {}; }
    else pane.querySelectorAll(".item").forEach(x => x.remove());  // cards from the step before
    if (s.bars) showBars(s.bars, s.axis);
    else if (s.items) showItems(s.items);
    if (s.big) { const v = $("bigv"); v.textContent = s.big.text; v.className = "v " + (s.big.cls || "") + (s.big.text.length > 5 ? " word" : "");
      $("bigc").textContent = s.big.cap || ""; $("bign").textContent = s.big.note || ""; }
    if (s.card) { $("hd").textContent = s.card.hd || ""; $("chip").textContent = s.card.chip || "";
      $("chip").className = "chip " + (s.card.cls || ""); $("chip").hidden = !s.card.chip; $("why").textContent = s.card.why || "";
      $("rows").textContent = "";
      (s.card.rows || []).forEach(([k, v]) => { const r = el("div", "row", k + ": "); r.appendChild(el("b", "", v)); $("rows").appendChild(r); }); }
    $("big").classList.toggle("on", !!s.big);
    $("card").classList.toggle("on", !!s.card);
    nums.forEach((b, i) => b.classList.toggle("done", i <= n));
    if (chan && started && !measuring) chan.postMessage({id: s.id, hold: HOLD});
  }
  function fit() {  // one size for every step, set by the tallest, so nothing jumps between steps or gets cut off
    if (!innerWidth || !innerHeight) return;  // a hidden tab has no size yet
    const wrap = $("wrap"), keep = cur;
    wrap.style.transform = wrap.style.width = "";
    let h = 0;
    measuring = true;  // these redraws are for sizing only, so the teleprompter is not told about them
    try {
      for (let i = 0; i <= LAST; i++) { show(i); h = Math.max(h, document.documentElement.scrollHeight); }
      const k = Math.min(1, innerHeight / h);
      if (k < 1) { wrap.style.transform = `scale(${k})`; wrap.style.width = 100 / k + "%"; }
      show(keep);
    } finally { measuring = false; }
  }
  const tip = $("tip");  // hovering over a dot shows that claim
  field.addEventListener("mousemove", e => {
    const d = e.target.closest(".dot"), t = d && D.steps[cur].dots && D.tips[+d.dataset.i];
    if (!t) { tip.hidden = true; return; }
    tip.textContent = ""; tip.append(el("div", "hd", t.claim), el("span", "chip " + t.cls, t.verdict));
    const r = el("div", "", "Filed: "); r.append(el("b", "", t.filed)); tip.append(r);
    if (t.why) tip.append(el("p", "", t.why));
    tip.hidden = false;
    const b = d.getBoundingClientRect(), w = tip.offsetWidth, h = tip.offsetHeight;
    const x = b.right + 10 + w < innerWidth ? b.right + 10 : Math.max(4, b.left - w - 10);
    tip.style.left = x + "px"; tip.style.top = Math.max(4, Math.min(b.top + b.height / 2 - h / 2, innerHeight - h - 4)) + "px";
  });
  field.addEventListener("mouseleave", () => tip.hidden = true);
  function nextTab() {  // open the next tab that has a walkthrough, which then starts when it comes into view
    try {
      const tabs = window.frameElement.closest('[data-testid="stTabs"]').querySelectorAll('[role="tab"]');
      if (tabs[D.next] && visible && !byHand) tabs[D.next].click();
    } catch (e) {}
  }
  function tick() {
    if (cur < LAST) { show(cur + 1); timer = setTimeout(tick, HOLD); }
    else { stop(); if (!byHand) setTimeout(nextTab, 1200); }
  }
  function start() { if (cur === LAST) show(0); play.textContent = "Pause"; timer = setTimeout(tick, HOLD); }
  function stop() { clearTimeout(timer); timer = null; play.textContent = cur === LAST ? "Replay" : "Play"; }
  play.onclick = () => { byHand = true; timer ? stop() : start(); };
  show(0);
  // a tab's page is hidden until the tab is opened, so it starts playing the first time it comes into view and pauses when hidden
  new IntersectionObserver(es => {
    visible = es[es.length - 1].isIntersecting;
    if (visible && !started) { started = true; fit(); show(0); start(); }
    else if (!visible && timer) stop();
  }, {threshold: .25}).observe($("wrap"));
  // a browser tab in the background gets no view changes, so stop there too rather than play on unseen
  document.addEventListener("visibilitychange", () => { if (document.hidden) { visible = false; if (timer) stop(); } });
  // the results open below the number tiles, so the first walkthrough brings the tabs up to the top of the screen
  // (70px down, clear of Streamlit Cloud's top bar) to be seen, and with it starts playing
  if (D.tab === 0) try { const t = window.frameElement.closest('[data-testid="stTabs"]'); t.style.scrollMarginTop = "70px";
    t.scrollIntoView({behavior: "smooth", block: "start"}); } catch (e) {}
  let lastW = innerWidth;  // a new width (or a hidden tab opening) changes how much fits, so size it again
  addEventListener("resize", () => { if (innerWidth !== lastW) { lastW = innerWidth; fit(); } });
}
</script></body></html>"""
