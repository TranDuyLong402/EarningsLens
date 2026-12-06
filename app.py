"""EarningsLens: a multi-agent earnings call analyzer.

Run:  streamlit run app.py
"""
from __future__ import annotations

import html
import io
import os
import re
import threading
import time
from datetime import date, datetime

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components

from agents.financials_agent import LABELS, fmt_change, fmt_value
from core.llm import DEFAULT_MODELS, FACTCHECK_MODELS, LLM, LLMError
from core.orchestrator import Orchestrator, error_details
from data_sources.roic import RoicClient
from data_sources.sec_edgar import SecEdgarClient
from ui.captcha import captcha_png, new_code
from ui import stories
from ui.icons import ICONS
from ui.styles import CSS

st.set_page_config(page_title="EarningsLens · Earnings Call Analyzer", page_icon=":material/query_stats:", layout="wide")
st.markdown(CSS, unsafe_allow_html=True)

# A teleprompter for recording the demo video: open ?prompter=1 in a second window and it shows the line for whatever
# step the walkthroughs are on. The script sits beside the repo, not in it, so on the hosted app this does nothing.
PROMPTER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "demo-prompter.html")
if st.query_params.get("prompter") and os.path.exists(PROMPTER):
    with open(PROMPTER, encoding="utf-8") as f:
        components.html(f.read(), height=900)
    st.stop()

BLUE, ORANGE, AQUA, RED, GRAY = "#257de0", "#f47230", "#00b894", "#ec4647", "#efefef"
CHART_FONT = dict(family='"Source Sans", "Source Sans Pro", sans-serif', color="#4a5568", size=13)  # the page's own font

PIPELINE_LAYOUT = [
    ["Orchestrator"],
    ["Transcript Agent", "Financials Agent"],
    ["Guidance & KPI Agent", "Tone Agent"],
    ["Fact-Check Agent"],
    ["Report Agent"],
]
# One line on what each agent does. Shown on the landing page and when the mouse hovers over a tile.
ABOUT = {
    "Orchestrator": "Checks the ticker, runs the agents in order, and hands each one only the data it needs.",
    "Transcript Agent": "Fetches the call and separates scripted remarks from live analyst Q&A.",
    "Financials Agent": "Pulls reported GAAP results from SEC EDGAR, the ground truth.",
    "Guidance & KPI Agent": "Extracts every forward target, KPI and checkable claim.",
    "Tone Agent": "Scores sentiment and flags hedging and dodged questions.",
    "Fact-Check Agent": "Tests management's claims against what was actually filed.",
    "Report Agent": "Writes the final investor brief.",
}


# ---------------------------------------------------------------- settings
def secret(name: str) -> str:
    try:
        if name in st.secrets:
            return str(st.secrets[name])
    except Exception:
        pass
    return os.environ.get(name, "")


if secret("ANTHROPIC_API_KEY"):
    # Hosted app: keys and model come from secrets only. Visitors see no settings, so nobody can
    # switch to a more expensive model on the team's key.
    provider, key_name = "anthropic", "ANTHROPIC_API_KEY"
    llm_key, model = secret(key_name), secret("LLM_MODEL") or DEFAULT_MODELS[provider]
    roic_key, sec_ua = secret("ROIC_API_KEY"), secret("SEC_USER_AGENT")
else:
    # Local development without a secrets file: paste your own keys here.
    with st.sidebar:
        st.markdown("### Settings")
        provider = st.selectbox("AI model provider", ["anthropic", "gemini"],
                                format_func=lambda p: {"anthropic": "Anthropic Claude", "gemini": "Google Gemini"}[p])
        key_name = "ANTHROPIC_API_KEY" if provider == "anthropic" else "GEMINI_API_KEY"
        llm_key = secret(key_name) or st.text_input(f"{key_name}", type="password")
        model = st.text_input("Model", value=secret("LLM_MODEL") or DEFAULT_MODELS[provider])
        roic_key = secret("ROIC_API_KEY") or st.text_input("roic.ai API key (for live transcripts)", type="password",
                                                           help="Free key at roic.ai. It reads each company's latest 2 calls.")
        sec_ua = secret("SEC_USER_AGENT") or st.text_input("SEC contact (name + email)", placeholder="EarningsLens you@school.edu",
                                                          help="SEC asks every app to identify itself. No key needed.")
        st.caption("Keys set in `.streamlit/secrets.toml` are picked up automatically and hidden here.")

# ---------------------------------------------------------------- spend guards
# Every new analysis costs real money, so repeats are served from memory and new runs are capped.
MAX_RUNS_PER_DAY = int(secret("DAILY_RUN_LIMIT") or 30)   # across all visitors
MAX_RUNS_PER_VISIT = 8                                    # per browser session
CACHE_HOURS = 24


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def company_list(user_agent: str) -> dict:
    """Ticker to company name for every company the SEC lists, fetched once a day for the ticker suggestions."""
    return SecEdgarClient(user_agent).companies()


@st.cache_resource
def shared_store() -> dict:
    """One store for every visitor on this server: saved results and today's run count."""
    return {"lock": threading.Lock(), "results": {}, "day": "", "runs": 0}


def num(v):
    """The model does not always return the type we asked for: float if possible, else None."""
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- hero + input
# Once a result is on screen the hero shrinks to one line, so the brief starts near the top of the page.
compact = "result" in st.session_state
st.markdown(
    f'<div class="{"hero compact" if compact else "hero"}"><div class="brand">EarningsLens</div>'
    "<h1>What did management say, and was it true?</h1>"
    + ("" if compact else "<p>Six specialist agents read the earnings call, pull the company's SEC filings, and fact-check "
       "management's claims against the numbers it actually reported. You get an investor brief in a minute or two.</p>")
    + "</div>", unsafe_allow_html=True)

# ---------------------------------------------------------------- captcha (once per visit)
if secret("CAPTCHA").lower() != "off" and not st.session_state.get("human"):
    with st.container(border=True):
        st.markdown("**Quick check before you start.** Type the five characters in the picture.")
        code = st.session_state.setdefault("captcha_code", new_code())
        p1, p2 = st.columns([1, 2], vertical_alignment="center")
        p1.image(captcha_png(code), width=240)
        with p2.form("captcha", border=False, clear_on_submit=True):
            guess = st.text_input("Characters", max_chars=5, placeholder="Letters and numbers", label_visibility="collapsed")
            if st.form_submit_button("Continue", type="primary"):
                if guess.strip().upper() == code:
                    st.session_state["human"] = True
                else:
                    st.session_state["captcha_code"] = new_code()
                    st.session_state["captcha_miss"] = True
                st.rerun()
        if st.session_state.pop("captcha_miss", False):
            st.error("That didn't match. Here is a new picture to try.")
    st.stop()

with st.container(border=True):
    def use_example(t: str):
        st.session_state["ticker"] = t

    if compact:
        c1, c2, c3 = st.columns([1.6, 2.2, 1], vertical_alignment="bottom")
    else:  # the landing page has room for the example tickers on the same row
        c1, cx, c2, c3 = st.columns([1.6, 1.2, 1.9, 1], vertical_alignment="bottom")
        cx.markdown('<div class="exlab">Or try one</div>', unsafe_allow_html=True)  # styled to match the widget labels
        for col, t in zip(cx.columns(3), ("MSFT", "AAPL", "COST")):
            col.button(t, on_click=use_example, args=(t,), key=f"example_{t}", use_container_width=True)
    try:
        names = company_list(sec_ua)
    except Exception:  # caught out here so a failed fetch is tried again next time and is not saved for a day
        names = {}  # no suggestions, but the box still takes a typed ticker

    # Typing narrows the list to the closest matches, and picking one only fills the box. The Analyze button starts the
    # run, so a near match chosen by mistake (F brings up Fabrinet before Ford) costs nothing. Only if the list could
    # not be loaded does the box take free text.
    def listing(t: str) -> str:
        """The ticker and the company's name as the SEC writes it. A name run together, such as ServiceTitan, also gets
        its spaced form in brackets, because the box only finds a company when the typed letters and spaces match."""
        if t not in names:
            return t
        words = names[t].split()
        spaced = [re.sub(r"(?<=[a-z]{2})(?=[A-Z])", " ", w).strip(",.") for w in words]
        alias = " ".join(s for s, w in zip(spaced, words) if s != w.strip(",."))
        return f"{t}  {names[t]}" + (f" ({alias})" if alias else "")
    ticker = (c1.selectbox("Ticker or company", sorted(names), index=None, placeholder="e.g. MSFT or Microsoft", key="ticker",
                           accept_new_options=not names, format_func=listing)
              or "").upper().strip()
    source = c2.radio("Transcript", ["Latest call", "Previous call", "Upload / paste"], horizontal=True)
    go_btn = c3.button("Analyze call  →", type="primary", use_container_width=True)

    uploaded_text, period_override = None, None
    if source == "Upload / paste":
        u1, u2 = st.columns([2, 1])
        f = u1.file_uploader("Transcript file (.txt or .pdf)", type=["txt", "pdf"])
        pasted = u1.text_area("Or paste the transcript", height=120)
        pe = u2.date_input("Quarter end date (optional)", value=None,
                           help="Lets the Financials Agent match the right SEC quarter. Blank = latest filed quarter.")
        period_override = pe.isoformat() if isinstance(pe, date) else None
        if f is not None:
            if f.name.lower().endswith(".pdf"):
                from pypdf import PdfReader
                try:
                    uploaded_text = "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(f.read())).pages)
                except Exception:  # a damaged or password-protected file
                    st.error("That PDF could not be read. Try another file, or paste the transcript text.")
            else:
                uploaded_text = f.read().decode("utf-8", errors="ignore")
        if not (uploaded_text or "").strip() and pasted.strip():  # pasted text also stands in for a file that could not be read
            uploaded_text = pasted


# ---------------------------------------------------------------- pipeline view
def render_pipeline(state: dict, compact: bool = False) -> str:
    """compact=True draws one slim line per agent (name and status only) for the finished-results view."""
    cols = []
    for stage in PIPELINE_LAYOUT:
        cards = []
        for name in stage:
            s = state.get(name, {"status": "waiting", "msg": "Waiting"})
            label = {"waiting": "Waiting", "running": "Running", "done": "Done", "error": "Error", "skipped": "Skipped"}[s["status"]]
            if s["status"] == "running":
                label = '<span class="pulse"></span>Running'
            if s["status"] == "done" and s.get("t"):
                label = f"{s['t']:.1f}s" if compact else f"Done · {s['t']:.1f}s"
            # slim tiles hide the message, so hovering shows what the agent does and what it found
            tip = f'<div class="tip"><b>{html.escape(ABOUT[name])}</b>{html.escape(s.get("msg", ""))}</div>' if compact else ""
            cards.append(f'<div class="agent {s["status"]}"><div class="top"><span class="icon">{ICONS[name]}</span>'
                         f'<span class="nm">{name.replace(" Agent", "") if compact else name}</span></div><span class="st">{label}</span>'
                         f'<div class="msg">{html.escape(s.get("msg", ""))}</div>{tip}</div>')
        cols.append(f'<div class="stage">{"".join(cards)}</div>')
    return f'<div class="{"pipe compact" if compact else "pipe"}">' + '<div class="arrow">→</div>'.join(cols) + "</div>"


# ---------------------------------------------------------------- error popup
def problem(who: str, message: str, at: str, details: dict) -> dict:
    """One line of the error report. An agent that was skipped has no error of its own, so it gets the type Skipped."""
    return {"agent": who, "message": message[:400], "at": at, "when": f"{datetime.now():%b %d %Y, %H:%M:%S}",
            "type": details.get("type", "Skipped"), "where": details.get("where", "")}


def error_button(key: str):
    if st.button("Show error details", key=key):
        st.session_state.pop("problems_seen", None)  # the check at the bottom of this file then opens the popup


@st.dialog("Something went wrong", width="large")
def error_popup(problems: list):
    n = len(problems)
    st.write(f"This analysis hit {n} problem{'' if n == 1 else 's'}. To report {'it' if n == 1 else 'them'}, "
             "copy the report at the bottom and send it to the EarningsLens team.")
    report = [f"EarningsLens error report, {problems[0]['when']}", f"Request: {ticker or 'no ticker'}, {source}, model {model}, fact-check model {FACTCHECK_MODELS.get(provider)}", ""]
    for i, p in enumerate(problems, 1):
        facts = " · ".join(x for x in (p["type"], p["where"], p["at"]) if x)
        st.markdown(f'<div class="card"><div class="t">{html.escape(p["agent"])}</div><div class="muted">{html.escape(facts)}</div>'
                    f'<div style="margin-top:6px">{html.escape(p["message"])}</div></div>', unsafe_allow_html=True)
        report += [f"{i}. {p['agent']}: {facts}", f"   {p['message']}"]
    st.code("\n".join(report), language=None, wrap_lines=True)


def run_pipeline():
    if not ticker:
        st.warning("Enter a ticker symbol to start.")
        return
    if not llm_key:
        st.error(f"Add your {key_name} in the sidebar to run the agents.")
        return
    if not sec_ua or "@" not in sec_ua:
        st.error("An SEC contact (a name and an email) is not set up. SEC requires one.")
        return
    if source != "Upload / paste" and not roic_key:
        st.error("No roic.ai API key is set up. Switch to Upload / paste to use your own transcript.")
        return
    if source == "Upload / paste" and not uploaded_text:
        st.error("Upload or paste a transcript first.")
        return
    if source == "Upload / paste" and len(uploaded_text.strip()) < 2000:  # the Transcript Agent's own minimum
        st.error("That transcript is too short to analyze. A full earnings call runs to several thousand words. "
                 "If it came from a PDF, the file may hold scanned pages with no text in them.")
        return
    shared, cache_key = shared_store(), None
    if source != "Upload / paste":  # uploads are private to the visitor and never saved
        cache_key = (ticker, source, provider, model)
        hit = shared["results"].get(cache_key)
        if hit and time.time() - hit["at"] < CACHE_HOURS * 3600:
            st.session_state.update(result=hit["result"], pipeline_state=hit["state"], log=hit["log"], log_secs=hit["secs"], from_cache=True)
            st.rerun()
    if st.session_state.get("runs", 0) >= MAX_RUNS_PER_VISIT:
        st.error(f"You've run {MAX_RUNS_PER_VISIT} new analyses in this visit, which is the limit. "
                 "Companies already analyzed today still open instantly.")
        return
    with shared["lock"]:
        today = date.today().isoformat()
        if shared["day"] != today:
            shared["day"], shared["runs"] = today, 0
        allowed = shared["runs"] < MAX_RUNS_PER_DAY
        if allowed:
            shared["runs"] += 1
    if not allowed:
        st.error("EarningsLens has reached today's limit for new analyses. Companies already analyzed today "
                 "still open instantly. New ones work again tomorrow.")
        return
    st.session_state["runs"] = st.session_state.get("runs", 0) + 1
    try:
        llm = LLM(provider, llm_key, model or None)
        judge = LLM(provider, llm_key, FACTCHECK_MODELS[provider])  # the Fact-Check Agent's stronger model
        orch = Orchestrator(llm, SecEdgarClient(sec_ua), RoicClient(roic_key) if roic_key else None, factcheck_llm=judge)
    except (LLMError, ValueError) as e:
        st.error(str(e))
        return

    st.markdown("#### Agent pipeline")
    panel = st.empty()
    log_box = st.expander("Live agent log", expanded=True)
    log_area = log_box.container(key="livelog").empty()  # the key gives the box a fixed height that scrolls (see styles)
    state, log, secs, began = {}, [], [], time.time()  # secs[i] is how far into the run log line i arrived
    problems = []  # every error or skipped agent, for the error popup
    panel.markdown(render_pipeline(state), unsafe_allow_html=True)

    for ev in orch.run(ticker, uploaded_transcript=uploaded_text if source == "Upload / paste" else None,
                       period_end_override=period_override, which_call=1 if source == "Previous call" else 0):
        if ev.kind == "finished":
            if ev.data["context"].get("transcript") is None:
                # stopped before the transcript was ready (a wrong ticker, or no call found), so this attempt does not count
                st.session_state["runs"] = max(0, st.session_state["runs"] - 1)
                with shared["lock"]:
                    shared["runs"] = max(0, shared["runs"] - 1)
            st.session_state["result"] = ev.data
            st.session_state["pipeline_state"] = state
            st.session_state["log"] = log
            st.session_state["log_secs"] = secs
            st.session_state["problems"] = problems
            if cache_key and ev.data.get("ok") and not ev.data.get("failed"):  # only complete runs are saved
                with shared["lock"]:
                    fresh = {k: v for k, v in shared["results"].items() if time.time() - v["at"] < CACHE_HOURS * 3600}
                    fresh[cache_key] = {"at": time.time(), "result": ev.data, "state": state, "log": log, "secs": secs}
                    shared["results"] = fresh
            break
        s = state.setdefault(ev.agent, {"status": "waiting", "msg": ""})
        if ev.kind == "start":
            s.update(status="running", msg=ev.message)
        elif ev.kind == "log":
            s["msg"] = ev.message
        elif ev.kind == "done":
            s.update(status="done", t=ev.elapsed, msg=ev.message if ev.agent == "Orchestrator" else s.get("msg", ""))
        elif ev.kind == "error":
            s.update(status="error", msg=ev.message)
        elif ev.kind == "skipped":
            s.update(status="skipped", msg=ev.message)
        if ev.kind in ("error", "skipped"):
            problems.append(problem(ev.agent, ev.message, f"{time.time() - began:.1f} seconds into the run", ev.data))
        if ev.kind in ("log", "error", "skipped") or (ev.kind == "start" and ev.agent == "Orchestrator"):
            log.append(f"**{ev.agent}:** {ev.message}")
            secs.append(time.time() - began)
        panel.markdown(render_pipeline(state), unsafe_allow_html=True)
        log_area.markdown("\n\n".join(log))
    st.rerun()


if go_btn:
    for k in ("result", "from_cache", "problems", "problems_seen"):
        st.session_state.pop(k, None)
    try:
        run_pipeline()
    except Exception as e:  # anything unplanned still reaches the error popup, not a bare crash page
        st.session_state["problems"] = [problem("App", str(e) or "No message", "while running the analysis", error_details(e))]


# ---------------------------------------------------------------- results
# Plain-English meaning of each verdict, shown when the mouse hovers over its label.
VERDICT_HELP = {
    "Supported": "The filed numbers match the claim, allowing for normal rounding.",
    "Partially supported": "Right in direction but overstated or understated, or only true on a narrower basis.",
    "Contradicted": "The filed numbers clearly disagree with the claim.",
    "Non-GAAP": "The claim uses an adjusted (non-GAAP) figure, so the filings cannot confirm it directly.",
    "Unverifiable": "The filings do not contain this figure, or the quarter has not been filed yet.",
}


def verdict_chip(v: str, count=None) -> str:
    cls, icon = {"Supported": ("v-sup", "✓"), "Partially supported": ("v-par", "◐"), "Contradicted": ("v-con", "✕"),
                 "Non-GAAP": ("v-ng", "≈"), "Unverifiable": ("v-ng", "?")}.get(v, ("v-ng", "?"))
    help_text = VERDICT_HELP.get(v or "Unverifiable")  # a label the model made up gets no hover card
    tip = f'<span class="tip">{help_text}</span>' if help_text else ""
    n = "" if count is None else f" {count}"  # the summary row shows how many claims got this verdict
    return f'<span class="verdict {cls}">{icon} {html.escape(v or "Unverifiable")}{n}{tip}</span>'


def chart_layout(fig, h=320, **kw):
    fig.update_layout(height=h, margin=dict(l=10, r=10, t=36, b=10), font=CHART_FONT, plot_bgcolor="#fff",
                      paper_bgcolor="#fff", hoverlabel=dict(bgcolor="#fff", font_size=13), **kw)
    fig.update_xaxes(showgrid=False, linecolor="#e6e9ef")
    fig.update_yaxes(gridcolor="#f0f2f6", zeroline=False)
    return fig


def show_results(res: dict):
    ctx = res["context"]
    t, rep, fc, snap, tone, g, fin = (ctx.get(k) or {} for k in
                                      ("transcript", "report", "factcheck", "snapshot", "tone", "guidance", "financials"))

    # a finished run gets the slim pipeline so the brief fits on one screen (a failed run keeps the full cards)
    st.markdown(render_pipeline(st.session_state.get("pipeline_state", {}), compact=bool(res.get("ok"))), unsafe_allow_html=True)
    if not res.get("ok"):
        st.error(f"The pipeline stopped: {ctx.get('_fatal') or 'see the agent log below'}")
        error_button("err_stopped")
        with st.expander("Agent log", expanded=True):
            st.markdown("\n\n".join(st.session_state.get("log", [])))
        return
    if res.get("failed"):
        st.warning("Some agents hit problems, so parts of this brief are limited: " + ", ".join(res["failed"]))
        error_button("err_partial")
    if st.session_state.get("from_cache"):
        st.caption("Saved analysis from the last 24 hours, shown instantly without a new run.")

    sig = rep.get("signal", "Mixed")
    bcls = {"Positive": "b-pos", "Mixed": "b-mix", "Negative": "b-neg"}.get(sig, "b-mix")
    bicon = {"Positive": "▲", "Mixed": "◆", "Negative": "▼"}.get(sig, "◆")
    head = (f'<div class="rhead"><span class="co">{html.escape(t.get("company", ticker))}</span>'
            f'<span class="per">{html.escape(t.get("fiscal_period") or "")} earnings call</span>'
            f'<span class="badge {bcls}">{bicon} {html.escape(str(sig))} signal</span></div>'
            f'<div class="muted" style="margin-top:4px">{html.escape(rep.get("signal_reason", ""))}</div>')

    # --- trend period: which filed quarters the two sparklines and the two charts cover. It cannot move the brief, the
    # signal or the verdicts, because those belong to one call. The Transcript choice at the top picks the call.
    allq, call_end, trend = fin.get("quarters") or [], snap.get("period_end") if snap.get("available") else None, []
    if allq and call_end:
        upto = [x for x in allq if x["period_end"] <= call_end]  # a trend ends at the quarter the call is about
        h1, h2, h3 = st.columns([2.6, 1, 1.1], vertical_alignment="bottom")
        h1.markdown(head, unsafe_allow_html=True)
        choice = h2.selectbox("Trend period", ["Last 4 quarters", "Last 8 quarters", "Last 12 quarters", "This calendar year",
                                               "Last calendar year", "Custom range"], index=2, key="trend",
                              help="The quarters shown in the two sparklines and in the charts under Was it true. The brief, the "
                                   "signal and the verdicts belong to the one call chosen at the top, so they do not change with this.")
        if choice == "Custom range":
            first, last = date.fromisoformat(allq[0]["period_end"]), date.fromisoformat(allq[-1]["period_end"])
            span = h3.date_input("From and to", (first, last), min_value=first, max_value=last, key="trend_dates")
            # one date means the second is still being picked, so the full set stays on screen until then
            trend = [x for x in allq if span[0].isoformat() <= x["period_end"] <= span[1].isoformat()] if len(span) == 2 else upto[-12:]
        elif "calendar year" in choice:
            year = str(int(call_end[:4]) - (1 if choice.startswith("Last") else 0))
            trend = [x for x in upto if x["period_end"][:4] == year]
        else:
            trend = upto[-int(choice.split()[1]):]
        if not trend:  # say so, and keep the sparklines and charts on the same quarters as each other
            trend = upto[-12:]
            st.caption("No filed quarter falls in that period, so the latest 12 quarters are shown.")
    else:
        st.markdown(head, unsafe_allow_html=True)

    def sparkline(key, kind) -> str:
        """An area sparkline for the bottom of a number tile. It has no axes: the line is scaled to its own range, the
        blue dot is the call's quarter, and grey dots mark the highest and lowest quarter. Moving the mouse along it
        reads off each quarter. All of it is HTML and CSS (see ui/styles.py), because Streamlit runs no page scripts."""
        pts = [(x["period_end"], x[key]) for x in trend if x.get(key) is not None]
        if len(pts) < 2:
            return ""
        vals, n, height, top, bottom = [v for _, v in pts], len(pts), 68, 8, 54
        lo, hi = min(vals), max(vals)
        xs = [1.5 + i * 97 / (n - 1) for i in range(n)]                              # percent of the tile's width
        ys = [bottom - (v - lo) / ((hi - lo) or 1) * (bottom - top) for v in vals]   # pixels from the top of the plot
        line = " ".join(f"{x:.2f},{y:.1f}" for x, y in zip(xs, ys))

        def month(end):
            return f"{date.fromisoformat(end):%b %Y}"
        at = next((i for i, (end, _) in enumerate(pts) if end == call_end), None)  # no blue dot if the call's quarter is outside the period
        marks = ""
        for v in ({hi, lo} if hi != lo else ()):
            i = vals.index(v)
            if i != at:  # the value sits beside its dot, on whichever side has room, and shows while the mouse is on the tile
                side = f"left:calc({xs[i]:.2f}% + 7px)" if i < n / 2 else f"right:calc({100 - xs[i]:.2f}% + 7px)"
                marks += (f'<i class="dot ext" style="left:{xs[i]:.2f}%;top:{ys[i]:.1f}px"></i>'
                          f'<span class="hl" style="{side};top:{ys[i] + (-15 if v == hi else 1):.1f}px">{fmt_value(v, kind)}</span>')
        hits = "".join(f'<span class="hit"><i class="dot" style="left:{x:.2f}%;top:{y:.1f}px"></i>'
                       f"<em>{month(end)} <b>{fmt_value(v, kind)}</b></em></span>" for (end, v), x, y in zip(pts, xs, ys))
        return (f'<div class="spw"><div class="tf">{month(pts[0][0])} to {month(pts[-1][0])} · {n} quarters</div><div class="plot">'
                f'<svg viewBox="0 0 100 {height}" preserveAspectRatio="none"><polygon points="0,{height} {line} 100,{height}"/>'
                f'<polyline points="{line}"/></svg>{marks}'
                + (f'<i class="dot last" style="left:{xs[at]:.2f}%;top:{ys[at]:.1f}px"></i>' if at is not None else "") +
                f'<div class="hits">{hits}</div></div></div>')

    rows = {r["key"]: r for r in snap.get("rows", [])} if snap.get("available") else {}
    sparks = {k: sparkline(k, kind) for k, kind in (("revenue", "usd"), ("eps_diluted", "per_share"))}
    tall = " tall"  # one height for all four tiles, set by the sparklines and the donut
    k1, k2, k3, k4 = st.columns(4)

    def na(why: str) -> str:
        """An n/a that says why when the mouse is over it."""
        return f'<span class="na">n/a<span class="tip">{html.escape(why)}</span></span>'

    def kpi(col, label, value, sub, tip, why="", spark="", chart=""):
        """why is the reason a tile shows n/a. It leads the hover card, ahead of what the tile means.
        spark goes along the bottom of the tile. chart sits to the left of the value."""
        tip = (f"<b>{html.escape(why)}</b>" if why else "") + tip
        words = f'<div class="val">{html.escape(str(value))}</div><div class="sub">{html.escape(str(sub))}</div>'
        col.markdown(f'<div class="kpi{tall}"><div class="lab">{label}</div>'
                     + (f'<div class="row">{chart}<div>{words}</div></div>' if chart else words)
                     + f'{spark}<div class="tip">{tip}</div></div>', unsafe_allow_html=True)

    no_filings = "This is n/a because the SEC filings for this company could not be loaded."
    no_year_ago = "The change is n/a because the year-ago figure is missing or zero."
    r = rows.get("revenue")
    kpi(k1, "Revenue (SEC)", fmt_value(r["current"], "usd") if r else "n/a", f"{fmt_change(r['yoy'], 'usd')} YoY" if r else "Not available",
        "Revenue for the quarter as filed with the SEC. YoY is the change from the same quarter a year earlier.",
        why=(no_filings if not rows else "This is n/a because the filings give no current revenue figure this app can read.") if not r
        else no_year_ago if r["yoy"] is None else "", spark=sparks["revenue"])
    r = rows.get("eps_diluted")
    estimated = bool(r and r.get("estimated"))
    kpi(k2, "Diluted EPS (estimate)" if estimated else "Diluted EPS (GAAP)", fmt_value(r["current"], "per_share") if r else "n/a",
        f"{fmt_change(r['yoy'], 'usd')} YoY" if r else "n/a",
        "Profit per share under standard accounting rules (GAAP), counting shares that stock awards could still add."
        + (" This quarter is an estimate: the full-year figure minus the first nine months, because fourth-quarter "
           "earnings per share are not filed on their own." if estimated else ""),
        why=(no_filings if not rows else "This is n/a because the company's filings do not give diluted EPS for this quarter.") if not r
        else no_year_ago if r["yoy"] is None else "", spark=sparks["eps_diluted"])
    cs = fc.get("credibility_score")
    # how many claims were compared with a filed number. The other verdicts mean the filings could not settle the claim
    tested = sum(c.get("verdict") in ("Supported", "Partially supported", "Contradicted") for c in fc.get("checks", []))
    if cs is not None:
        no_score = ""
    elif not snap.get("available"):
        no_score = "No claim could be checked because the SEC filings for this company could not be loaded."
    elif not fc.get("checks"):
        no_score = "No claim could be checked because management made no checkable claims about reported results."
    elif snap.get("note"):
        no_score = "No claim could be checked. " + snap["note"]
    else:
        no_score = ("No claim could be checked because each one was an adjusted (non-GAAP) figure "
                    "or was about something the filings do not contain.")
    # The donut's arc is the score out of 100, in the same three colours as the verdicts. Green from 80 means at least
    # four in five tested claims held up. Amber from 50 means most did. Red below 50 means most did not.
    word, colour = (("n/a", "") if cs is None else ("Held up well", "good") if cs >= 80
                    else ("Mixed", "warn") if cs >= 50 else ("Did not hold up", "crit"))
    donut = ('<div class="donut"><svg viewBox="0 0 36 36"><circle class="track" cx="18" cy="18" r="15.9155"/>'
             + (f'<circle class="{colour}" cx="18" cy="18" r="15.9155" stroke-dasharray="{cs} {100 - cs}" stroke-dashoffset="25"/>'
                if cs is not None else "")  # that radius makes the ring 100 units round, so the dash length is the score
             + f'</svg><span>{cs if cs is not None else "n/a"}</span></div>')
    kpi(k3, "Management credibility", word,
        f"{tested} of {len(fc.get('checks', []))} claims could be tested" if cs is not None else "No claim could be checked",
        "A score out of 100, worked out from the verdicts: a supported claim counts 1, a partially supported claim counts "
        "half and a contradicted claim counts 0, as a share of the claims that could be tested against filed numbers. "
        "Green is 80 or more, amber is 50 to 79 and red is below 50.", why=no_score, chart=donut)
    ts = tone.get("overall_score")
    kpi(k4, "Tone", tone.get("confidence_label") or "n/a", f"Sentiment {ts:+.2f}" if isinstance(ts, (int, float)) else "n/a",
        "The label is how management sounded overall, from Very confident down to Defensive. "
        "Sentiment runs from -1 (very negative) to +1 (very positive).",
        why="" if tone.get("confidence_label") else "This is n/a because the Tone Agent did not finish, so there is no tone reading.")

    if snap.get("note"):
        st.markdown(f'<div class="note">{html.escape(snap["note"])}</div>', unsafe_allow_html=True)

    # the tabs follow the story in order: the summary, what management said, whether it held up, how they sounded,
    # and last how the agents got there
    tabs = st.tabs(["Summary", "What they said", "Was it true", "How they sounded", "How the agents worked"])

    # each tab's animated walkthrough, built from this run's output (ui/stories.py). One that ends on its own opens the
    # next tab that has one, so after a run they play in order
    vids = [stories.summary(t, rep), stories.said(g), stories.claims(fc.get("checks", [])), stories.sounded(tone),
            stories.agents(st.session_state.get("pipeline_state", {}), PIPELINE_LAYOUT[1:])]

    def video(tab: int):
        page = stories.page(vids[tab], tab, next((j for j in range(tab + 1, len(vids)) if vids[j]), -1),
                            stories.claim_tips(fc.get("checks", [])) if tab == 2 else None)
        if page:
            components.html(page, height=480)

    def label(text: str):
        """A small grey heading, the same style as the labels on the number tiles."""
        st.markdown(f'<div class="seclab">{text}</div>', unsafe_allow_html=True)

    def table(headers, rows, cls="fin"):
        """A plain HTML table in the app's own style. Streamlit's dataframe cannot right-align text or wrap long quotes.
        Cells go in as HTML, so anything that came from the model must be escaped first (see cell)."""
        head = "".join(f"<th>{h}</th>" for h in headers)
        body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
        st.markdown(f'<table class="{cls}"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>', unsafe_allow_html=True)

    def cell(v) -> str:
        return "" if v is None else html.escape(str(v))

    def nf(v: float) -> str:
        return f"{v:,.10g}"  # 1200 becomes 1,200 and 35.1 stays 35.1

    # --- summary
    with tabs[0], st.container(key="brief"):  # the key gives ui/styles.py a class to style the lists by
        video(0)
        if rep.get("tldr"):
            st.markdown('<div class="tldr"><div class="seclab">Key points</div><ul>'
                        + "".join(f"<li>{html.escape(str(x))}</li>" for x in rep["tldr"]) + "</ul></div>", unsafe_allow_html=True)
        secs = rep.get("sections") or {}
        a, b = st.columns(2)
        # the two list sections sit in different columns so neither column runs much longer than the other
        for col, keys in ((a, ["results", "guidance", "credibility", "risks"]), (b, ["tone"])):
            with col:
                for k in keys:
                    if secs.get(k):
                        label(k.capitalize())
                        st.markdown(secs[k])
        with b:
            if rep.get("watch_next_quarter"):
                label("What to watch next quarter")
                st.markdown("\n".join(f"- {w}" for w in rep["watch_next_quarter"]))
        st.caption("Generated by AI agents from public filings and call transcripts. An analytical summary, not investment advice.")
        st.download_button("Download brief", data=brief_markdown(t, rep, fc, snap),
                           file_name=f"{ticker or 'company'}_earnings_brief.md", mime="text/markdown")

    # --- what they said
    with tabs[1]:
        video(1)
        if g.get("headline"):
            label("Headline")
            st.markdown(g["headline"])
        # the model sometimes sends something that is not a row (a bare string, say), so keep only real rows
        gl = [x for x in g.get("guidance") or [] if isinstance(x, dict)]
        kpis = [x for x in g.get("kpis") or [] if isinstance(x, dict)]
        label("Forward guidance")
        if gl:
            def target(x):  # the range and its unit in one cell, such as "172 to 178 USD millions"
                lo, hi = num(x.get("low")), num(x.get("high"))
                if lo is None and hi is None:
                    return na("Management gave no number for this target.")
                rng = nf(lo) if hi in (None, lo) else (nf(hi) if lo is None else f"{nf(lo)} to {nf(hi)}")
                return f"{rng} {cell(x.get('unit'))}".strip()
            table(("Metric", "Period", "Target", "Change", "What they said"),
                  [(cell(x.get("metric")), cell(x.get("period")), target(x), cell(str(x.get("direction") or "").capitalize()),
                    cell(x.get("quote"))) for x in gl], cls="fin text")
        else:
            st.caption("No explicit forward guidance was given on this call.")
        label("Operating KPIs")
        if kpis:
            def value(x):  # a number gets thousands separators, anything else the model wrote is shown as it is
                n = num(x.get("value"))
                return f"{nf(n) if n is not None else cell(x.get('value'))} {cell(x.get('unit'))}".strip()
            table(("KPI", "Value", "Change", "What they said"),
                  [(cell(x.get("name")), value(x), cell(x.get("change")), cell(x.get("quote"))) for x in kpis], cls="fin text")
        else:
            st.caption("No operating KPIs disclosed.")
        if g.get("strategic_themes"):
            label("Strategic themes")
            cols = st.columns(min(3, len(g["strategic_themes"])))
            for i, th in enumerate(g["strategic_themes"]):
                cols[i % len(cols)].markdown(f'<div class="card"><div class="t">{html.escape(th.get("theme", ""))}</div>'
                                             f'<div class="muted">{html.escape(th.get("detail", ""))}</div></div>',
                                             unsafe_allow_html=True)

    # --- was it true: the verdict on each claim, then the filed numbers those verdicts rest on
    with tabs[2]:
        video(2)
        if fc.get("summary"):
            label("Summary")
            st.markdown(fc["summary"])
        checks = fc.get("checks", [])
        label("Claims checked")
        if checks:
            worst_first = ["Contradicted", "Partially supported", "Non-GAAP", "Unverifiable", "Supported"]

            def rank(c):  # a label the model made up sorts with Unverifiable
                return worst_first.index(c.get("verdict") if c.get("verdict") in worst_first else "Unverifiable")
            checks = sorted(checks, key=rank)  # claims with the same verdict stay in the order they were made
            counts = {}
            for c in checks:
                v = c.get("verdict") or "Unverifiable"
                counts[v] = counts.get(v, 0) + 1
            st.markdown('<div class="chips">' + "".join(verdict_chip(v, n) for v, n in counts.items()) + "</div>",
                        unsafe_allow_html=True)
            st.caption(f"{tested} of {len(checks)} claims could be tested against a number the company filed."
                       + (" The rest used adjusted figures or were about things the filings do not hold." if tested < len(checks) else "")
                       + (f" The credibility score of {cs} out of 100 comes from those tested claims: supported counts 1, "
                          "partially supported counts half and contradicted counts 0." if cs is not None else ""))
            claims_by_text = {c.get("claim"): c for c in g.get("claims") or []}

            def said(c):  # the quote, with the speaker in grey beneath it
                src = claims_by_text.get(c.get("claim"), {})
                if not src.get("quote"):
                    return na("No direct quote was captured for this claim.")
                return cell(src["quote"]) + (f'<div class="muted">{cell(src["speaker"])}</div>' if src.get("speaker") else "")
            table(("Claim", "What they said", "Filed", "Verdict", "Why"),
                  [(cell(c.get("claim")), said(c), cell(c.get("filed_value")) or na("The filings hold no matching figure for this claim."), verdict_chip(c.get("verdict")),
                    cell(c.get("explanation"))) for c in checks], cls="fin text")
        else:
            st.caption("No checkable claims about reported results were made.")

        if snap.get("available"):
            end = date.fromisoformat(snap["period_end"])
            label(f"The evidence: filed results for the quarter ended {end:%b} {end.day}, {end.year} "
                  '<span class="src">· source: SEC filings</span>')
            def amount(r, k):
                return fmt_value(r[k], r["kind"]) if r[k] is not None else na(
                    f"{r['metric']} is not in the company's filed data for that quarter.")

            def change(r, k):
                return fmt_change(r[k], r["kind"]) if r[k] is not None else na(
                    "A change cannot be worked out because one of the two figures is missing or zero.")
            table(("Metric", "This quarter", "Prior quarter", "vs prior quarter", "Year ago", "vs year ago"),
                  [(r["metric"] + (" (estimate)" if r.get("estimated") else ""), amount(r, "current"),
                    amount(r, "prior_quarter"), change(r, "qoq"), amount(r, "year_ago"), change(r, "yoy")) for r in snap["rows"]])

        if not fin.get("quarters"):
            st.info("The company's SEC filings could not be loaded, so there are no filed numbers to show.")
        else:
            q = pd.DataFrame(trend or fin["quarters"][-8:])  # the same quarters as the sparklines
            ends = [date.fromisoformat(e) for e in q["period_end"]]
            covers = f' <span class="src">· {ends[0]:%b %Y} to {ends[-1]:%b %Y}</span>'
            if "revenue" not in q:  # the Financials Agent left it out as out of date or missing
                q["revenue"] = float("nan")
            q["label"] = pd.to_datetime(q["period_end"]).dt.strftime("%b '%y")
            scale, unit = (1e9, "B") if q["revenue"].max() >= 1e9 else (1e6, "M")
            c1, c2 = st.columns(2)
            # Neither chart has a title or a legend underneath, so the two plots are the same size and their axes line up.
            fig = go.Figure(go.Bar(x=q["label"], y=q["revenue"] / scale, marker_color=BLUE, marker_cornerradius=4,
                                   hovertemplate="%{x}<br>Revenue $%{y:,.2f}" + unit + "<extra></extra>"))
            if snap.get("period_end") in set(q["period_end"]):
                idx = list(q["period_end"]).index(snap["period_end"])
                fig.data[0].marker.opacity = [1 if i == idx else 0.45 for i in range(len(q))]
            with c1:
                label("Quarterly revenue" + covers)
                if q["revenue"].notna().any():
                    st.plotly_chart(chart_layout(fig, xaxis=dict(tickangle=0), yaxis=dict(tickprefix="$", ticksuffix=unit)),
                                    use_container_width=True)
                else:
                    st.caption("The filings give no current revenue figure this app can read.")
            fig2 = go.Figure()
            for k, colr in (("gross_margin", BLUE), ("operating_margin", ORANGE), ("net_margin", AQUA)):
                if k in q and q[k].notna().any():
                    fig2.add_trace(go.Scatter(x=q["label"], y=q[k] * 100, name=LABELS[k], mode="lines+markers",
                                              line=dict(color=colr, width=2), marker=dict(size=8),
                                              hovertemplate="%{y:.1f}%<extra>" + LABELS[k] + "</extra>"))
            with c2:
                label("Margins" + covers)
                if fig2.data:
                    st.plotly_chart(chart_layout(fig2, hovermode="x unified", xaxis=dict(tickangle=0), yaxis=dict(ticksuffix="%"),
                                                 legend=dict(orientation="h", y=1.02, yanchor="bottom", x=1, xanchor="right")),
                                    use_container_width=True)
                else:
                    st.caption("A margin is profit as a share of revenue, so it needs a revenue figure.")

    # --- how they sounded
    with tabs[3]:
        video(3)
        if tone.get("tone_shift"):
            label("Script vs. live Q&A")
            st.markdown(tone["tone_shift"])
        c1, c2 = st.columns(2)
        ps, qs = tone.get("prepared_score"), tone.get("qa_score")
        if isinstance(ps, (int, float)) and isinstance(qs, (int, float)):
            fig = go.Figure(go.Bar(x=[qs, ps], y=["Analyst Q&A", "Prepared remarks"], orientation="h",
                                   marker_color=[BLUE if v >= 0 else RED for v in (qs, ps)], marker_cornerradius=4,
                                   text=[f"{qs:+.2f}", f"{ps:+.2f}"], textposition="outside",
                                   hovertemplate="%{y}: %{x:+.2f}<extra></extra>"))
            with c1:  # as on the revenue chart: a small label above, no title inside the chart
                label("Sentiment (−1 to +1)")
                st.plotly_chart(chart_layout(fig, 240, xaxis=dict(range=[-1.1, 1.1])), use_container_width=True)
        lex = tone.get("lexicon")
        if lex:
            fig = go.Figure()
            for name, key, colr in (("Hedging words", "hedge_per_k", ORANGE), ("Confident words", "confident_per_k", BLUE)):
                fig.add_trace(go.Bar(name=name, x=["Prepared remarks", "Analyst Q&A"],
                                     y=[lex["prepared"][key], lex["qa"][key]], marker_color=colr, marker_cornerradius=4,
                                     hovertemplate="%{x}: %{y:.1f} per 1k words<extra>" + name + "</extra>"))
            with c2:
                label("Language per 1,000 words")
                st.plotly_chart(chart_layout(fig, 240, barmode="group", bargap=0.35, bargroupgap=0.08,
                                             legend=dict(orientation="h", y=1.02, yanchor="bottom", x=1, xanchor="right")),
                                use_container_width=True)
        if tone.get("themes"):
            th = sorted(({**x, "score": num(x.get("score")) or 0} for x in tone["themes"]), key=lambda x: x["score"])
            fig = go.Figure(go.Bar(x=[x.get("score", 0) for x in th], y=[x.get("theme") for x in th], orientation="h",
                                   marker_color=[BLUE if x.get("score", 0) >= 0 else RED for x in th], marker_cornerradius=4,
                                   customdata=[x.get("note", "") for x in th],
                                   hovertemplate="<b>%{y}</b> %{x:+.2f}<br>%{customdata}<extra></extra>"))
            label("Sentiment by theme")
            st.plotly_chart(chart_layout(fig, 60 + 38 * len(th), xaxis=dict(range=[-1.05, 1.05])), use_container_width=True)
        a, b = st.columns(2)
        with a:
            label("Red flags")
            for f_ in tone.get("red_flags", []) or [{"flag": "None flagged"}]:
                st.markdown(f'<div class="card"><div class="t">{html.escape(f_.get("flag", ""))}</div>'
                            + (f'<div class="q">“{html.escape(f_["quote"])}”</div>' if f_.get("quote") else "") + "</div>",
                            unsafe_allow_html=True)
            label("Evasive answers")
            for e in tone.get("evasive_answers", []) or [{"topic": "None flagged"}]:
                st.markdown(f'<div class="card"><div class="t">{html.escape(e.get("topic", ""))}'
                            f'<span class="muted"> · {html.escape(e.get("analyst", "") or "")}</span></div>'
                            f'<div class="muted">{html.escape(e.get("why", "") or "")}</div>'
                            + (f'<div class="q">“{html.escape(e["quote"])}”</div>' if e.get("quote") else "") + "</div>",
                            unsafe_allow_html=True)
        with b:
            label("Green flags")
            for f_ in tone.get("green_flags", []) or [{"flag": "None flagged"}]:
                st.markdown(f'<div class="card"><div class="t">{html.escape(f_.get("flag", ""))}</div>'
                            + (f'<div class="q">“{html.escape(f_["quote"])}”</div>' if f_.get("quote") else "") + "</div>",
                            unsafe_allow_html=True)

    # --- how the agents worked: the run log, what each agent handed on, then the transcript they read
    with tabs[4]:
        video(4)
        left, right = st.columns([1.2, 1], gap="large")
        with left:
            lines, at = st.session_state.get("log", []), st.session_state.get("log_secs", [])
            label("Run log" + (f' <span class="src">· {at[-1]:.0f} seconds in all, with the wait before each step</span>' if at else ""))
            # each saved line looks like "**Tone Agent:** message", split so the messages line up in their own column
            rows = []
            for i, line in enumerate(lines):
                who, _, msg = line.removeprefix("**").partition(":** ")
                wait = f"+{at[i] - (at[i - 1] if i else 0):.1f}s" if i < len(at) else ""
                rows.append(f"<em>{wait}</em><i></i><b>{cell(who)}</b><span>{cell(msg)}</span>")
            st.markdown('<div class="runlog">' + "".join(rows) + "</div>", unsafe_allow_html=True)
        with right:
            label("What each agent handed on")
            for k, name in (("transcript", "Transcript Agent"), ("financials", "Financials Agent"),
                            ("guidance", "Guidance & KPI Agent"), ("tone", "Tone Agent"),
                            ("factcheck", "Fact-Check Agent"), ("report", "Report Agent")):
                if ctx.get(k) is not None:
                    with st.expander(name):
                        data = dict(ctx[k]) if isinstance(ctx[k], dict) else ctx[k]
                        if k == "transcript":
                            data = {kk: (v[:1500] + "…" if isinstance(v, str) and len(v) > 1500 else v) for kk, v in data.items()}
                        st.json(data, expanded=False)
        with st.container(key="transcript"):
            # the model sometimes sends something that is not a row (a bare string, say), so keep only real rows
            people = [p for p in t.get("participants") or [] if isinstance(p, dict)]
            questions = [q for q in t.get("analyst_questions") or [] if isinstance(q, dict)]

            def count(n, word):  # "1 analyst question" but "2 analyst questions"
                return f"{n} {word}{'' if n == 1 else 's'}"
            label("The transcript the agents read" + f' <span class="src">· {t.get("word_count", 0):,} words · source: {cell(t.get("source"))} · '
                  f"{count(len(people), 'participant')} · {count(len(questions), 'analyst question')}</span>")
            left, right = st.columns([1, 1.6], gap="large")
            with left:
                if people:
                    label("Participants")
                    table(("Name", "Role or firm", "Side"),
                          [(cell(p.get("name")), cell(p.get("title")), cell(str(p.get("side") or "").capitalize())) for p in people],
                          cls="fin text")
            with right:
                if questions:
                    label("Analyst questions")
                    table(("Analyst", "Firm", "Topic", "Question"),
                          [(cell(q.get("analyst")), cell(q.get("firm")), cell(q.get("topic")), cell(q.get("summary")))
                           for q in questions], cls="fin text")
            with st.expander("Prepared remarks"):
                st.text(t.get("prepared", "")[:60000])
            with st.expander("Analyst Q&A"):
                st.text(t.get("qa", "")[:60000] or "No Q&A section detected.")


def brief_markdown(t, rep, fc, snap) -> str:
    out = [f"# {t.get('company')}: {t.get('fiscal_period')} earnings call brief", "",
           f"**Signal:** {rep.get('signal')}. {rep.get('signal_reason', '')}", ""]
    out += ["## Key points"] + [f"- {x}" for x in rep.get("tldr", [])] + [""]
    for k, v in rep.get("sections", {}).items():
        out += [f"## {k.capitalize()}", v, ""]
    if fc.get("checks"):
        out += ["## Fact-check", "| Claim | Verdict | Filed |", "|---|---|---|"]
        out += [f"| {c.get('claim')} | {c.get('verdict')} | {c.get('filed_value') or ''} |" for c in fc["checks"]] + [""]
    out += ["## What to watch next quarter"] + [f"- {w}" for w in rep.get("watch_next_quarter", [])]
    out += ["", "_Generated by EarningsLens from SEC EDGAR filings and the call transcript. Not investment advice._"]
    return "\n".join(out)


if "result" in st.session_state:
    try:
        show_results(st.session_state["result"])
    except Exception as e:  # an oddly shaped model reply must not leave a traceback on screen or in the saved results
        store = shared_store()
        with store["lock"]:
            store["results"].pop((ticker, source, provider, model), None)
        st.error("Part of this analysis couldn't be displayed. Please run it again.")
        known = st.session_state.setdefault("problems", [])
        if not any(p["agent"] == "Results page" for p in known):  # this code runs again on every click, so add it once
            known.append(problem("Results page", str(e) or "No message", "while drawing the results", error_details(e)))
            st.session_state.pop("problems_seen", None)
        error_button("err_page")
else:
    if st.session_state.get("problems"):  # the run died before it produced any result at all
        st.error("The analysis stopped unexpectedly.")
        error_button("err_run")
    # how the app works, as the same kind of walkthrough the result tabs have (ui/stories.py)
    st.markdown('<div class="seclab">How it works</div>', unsafe_allow_html=True)
    components.html(stories.page(stories.landing(ABOUT)), height=480)

# opens by itself the first time a run reports a problem, and again whenever "Show error details" is clicked
if st.session_state.get("problems") and not st.session_state.get("problems_seen"):
    st.session_state["problems_seen"] = True
    error_popup(st.session_state["problems"])
