"""EarningsLens — a multi-agent earnings call analyzer.

Run:  streamlit run app.py
"""
from __future__ import annotations

import html
import io
import os
from datetime import date

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from agents.financials_agent import LABELS, fmt_change, fmt_value
from core.llm import DEFAULT_MODELS, LLM, LLMError
from core.orchestrator import Orchestrator
from data_sources.roic import RoicClient
from data_sources.sec_edgar import SecEdgarClient
from ui.styles import CSS

st.set_page_config(page_title="EarningsLens · Earnings Call Analyzer", page_icon="🔎", layout="wide")
st.markdown(CSS, unsafe_allow_html=True)

BLUE, ORANGE, AQUA, RED, GRAY = "#257de0", "#f47230", "#00b894", "#ec4647", "#efefef"
CHART_FONT = dict(family="Inter, -apple-system, Segoe UI, sans-serif", color="#4a5568", size=13)

PIPELINE_LAYOUT = [
    ["Orchestrator"],
    ["Transcript Agent", "Financials Agent"],
    ["Guidance & KPI Agent", "Tone Agent"],
    ["Fact-Check Agent"],
    ["Report Agent"],
]
ICONS = {"Orchestrator": "🧠", "Transcript Agent": "🎙️", "Financials Agent": "📊", "Guidance & KPI Agent": "🎯",
         "Tone Agent": "🧭", "Fact-Check Agent": "🔍", "Report Agent": "📝"}


# ---------------------------------------------------------------- settings
def secret(name: str) -> str:
    try:
        if name in st.secrets:
            return str(st.secrets[name])
    except Exception:
        pass
    return os.environ.get(name, "")


with st.sidebar:
    st.markdown("### ⚙️ Settings")
    provider = st.selectbox("AI model provider", ["anthropic", "gemini"],
                            format_func=lambda p: {"anthropic": "Anthropic Claude", "gemini": "Google Gemini"}[p])
    key_name = "ANTHROPIC_API_KEY" if provider == "anthropic" else "GEMINI_API_KEY"
    llm_key = secret(key_name) or st.text_input(f"{key_name}", type="password")
    model = st.text_input("Model", value=secret("LLM_MODEL") or DEFAULT_MODELS[provider])
    roic_key = secret("ROIC_API_KEY") or st.text_input("roic.ai API key (for live transcripts)", type="password",
                                                       help="Free key at roic.ai — reads each company's latest 2 calls.")
    sec_ua = secret("SEC_USER_AGENT") or st.text_input("SEC contact (name + email)", placeholder="EarningsLens you@school.edu",
                                                      help="SEC asks every app to identify itself. No key needed.")
    st.caption("Keys set in `.streamlit/secrets.toml` are picked up automatically and hidden here.")
    st.divider()
    st.markdown("**How it works**")
    st.caption("Six specialist AI agents, coordinated by an orchestrator, read the call, pull SEC filings, "
               "extract guidance, score tone, fact-check management, and write the brief.")


# ---------------------------------------------------------------- hero + input
st.markdown("""
<div class="hero">
  <div class="brand">EarningsLens</div>
  <h1>What did management say — and was it true?</h1>
  <p>Six AI agents read the earnings call, pull the company's SEC filings, and fact-check management's claims
  against the numbers it actually reported. You get an investor brief in about a minute.</p>
</div>
""", unsafe_allow_html=True)

with st.container(border=True):
    c1, c2, c3 = st.columns([1.1, 2.2, 1])
    ticker = c1.text_input("Ticker", value="", placeholder="e.g. NVDA", max_chars=10).upper().strip()
    source = c2.radio("Transcript", ["Latest call", "Previous call", "Upload / paste"], horizontal=True)
    c3.write("")
    c3.write("")
    go_btn = c3.button("Analyze call  →", type="primary", use_container_width=True)

    uploaded_text, period_override = None, None
    if source == "Upload / paste":
        u1, u2 = st.columns([2, 1])
        f = u1.file_uploader("Transcript file (.txt or .pdf)", type=["txt", "pdf"])
        pasted = u1.text_area("…or paste the transcript", height=120)
        pe = u2.date_input("Quarter end date (optional)", value=None,
                           help="Lets the Financials Agent match the right SEC quarter. Blank = latest filed quarter.")
        period_override = pe.isoformat() if isinstance(pe, date) else None
        if f is not None:
            if f.name.lower().endswith(".pdf"):
                from pypdf import PdfReader
                uploaded_text = "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(f.read())).pages)
            else:
                uploaded_text = f.read().decode("utf-8", errors="ignore")
        elif pasted.strip():
            uploaded_text = pasted


# ---------------------------------------------------------------- pipeline view
def render_pipeline(state: dict) -> str:
    cols = []
    for stage in PIPELINE_LAYOUT:
        cards = []
        for name in stage:
            s = state.get(name, {"status": "waiting", "msg": "Waiting"})
            label = {"waiting": "Waiting", "running": "Running", "done": "Done", "error": "Error", "skipped": "Skipped"}[s["status"]]
            if s["status"] == "running":
                label = '<span class="pulse"></span>Running'
            if s["status"] == "done" and s.get("t"):
                label = f"Done · {s['t']:.1f}s"
            cards.append(f'<div class="agent {s["status"]}"><div class="top"><span class="icon">{ICONS[name]}</span>'
                         f'<span class="nm">{name}</span></div><span class="st">{label}</span>'
                         f'<div class="msg">{html.escape(s.get("msg", ""))}</div></div>')
        cols.append(f'<div class="stage">{"".join(cards)}</div>')
    return '<div class="pipe">' + '<div class="arrow">→</div>'.join(cols) + "</div>"


def run_pipeline():
    if not ticker:
        st.warning("Enter a ticker symbol to start.")
        return
    if not llm_key:
        st.error(f"Add your {key_name} in the sidebar to run the agents.")
        return
    if not sec_ua or "@" not in sec_ua:
        st.error("Add an SEC contact (a name and an email) in the sidebar — SEC requires it.")
        return
    if source != "Upload / paste" and not roic_key:
        st.error("Add a roic.ai API key in the sidebar, or switch to Upload / paste.")
        return
    if source == "Upload / paste" and not uploaded_text:
        st.error("Upload or paste a transcript first.")
        return
    try:
        llm = LLM(provider, llm_key, model or None)
        orch = Orchestrator(llm, SecEdgarClient(sec_ua), RoicClient(roic_key) if roic_key else None)
    except (LLMError, ValueError) as e:
        st.error(str(e))
        return

    st.markdown("#### Agent pipeline")
    panel = st.empty()
    log_box = st.expander("Live agent log", expanded=True)
    log_area = log_box.empty()
    state, log = {}, []
    panel.markdown(render_pipeline(state), unsafe_allow_html=True)

    for ev in orch.run(ticker, uploaded_transcript=uploaded_text if source == "Upload / paste" else None,
                       period_end_override=period_override, which_call=1 if source == "Previous call" else 0):
        if ev.kind == "finished":
            st.session_state["result"] = ev.data
            st.session_state["pipeline_state"] = state
            st.session_state["log"] = log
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
        if ev.kind in ("log", "error", "skipped") or (ev.kind == "start" and ev.agent == "Orchestrator"):
            log.append(f"**{ICONS.get(ev.agent, '•')} {ev.agent}** — {ev.message}")
        panel.markdown(render_pipeline(state), unsafe_allow_html=True)
        log_area.markdown("\n\n".join(log[-14:]))
    st.rerun()


if go_btn:
    st.session_state.pop("result", None)
    run_pipeline()


# ---------------------------------------------------------------- results
def verdict_chip(v: str) -> str:
    cls, icon = {"Supported": ("v-sup", "✓"), "Partially supported": ("v-par", "◐"), "Contradicted": ("v-con", "✕"),
                 "Non-GAAP": ("v-ng", "≈"), "Unverifiable": ("v-ng", "?")}.get(v, ("v-ng", "?"))
    return f'<span class="verdict {cls}">{icon} {html.escape(v or "Unverifiable")}</span>'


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

    st.markdown("#### Agent pipeline")
    st.markdown(render_pipeline(st.session_state.get("pipeline_state", {})), unsafe_allow_html=True)
    if not res.get("ok"):
        st.error(f"The pipeline stopped: {ctx.get('_fatal') or 'see the agent log below'}")
        with st.expander("Agent log", expanded=True):
            st.markdown("\n\n".join(st.session_state.get("log", [])))
        return
    if res.get("failed"):
        st.warning("Some agents hit problems, so parts of this brief are limited: " + ", ".join(res["failed"]))

    st.divider()
    sig = rep.get("signal", "Mixed")
    bcls = {"Positive": "b-pos", "Mixed": "b-mix", "Negative": "b-neg"}.get(sig, "b-mix")
    bicon = {"Positive": "▲", "Mixed": "◆", "Negative": "▼"}.get(sig, "◆")
    st.markdown(f'<div class="rhead"><span class="co">{html.escape(t.get("company", ticker))}</span>'
                f'<span class="per">{html.escape(t.get("fiscal_period") or "")} earnings call</span>'
                f'<span class="badge {bcls}">{bicon} {sig} signal</span></div>'
                f'<div class="muted" style="margin-top:4px">{html.escape(rep.get("signal_reason", ""))}</div>',
                unsafe_allow_html=True)
    st.write("")

    rows = {r["key"]: r for r in snap.get("rows", [])} if snap.get("available") else {}
    k1, k2, k3, k4 = st.columns(4)

    def kpi(col, label, value, sub):
        col.markdown(f'<div class="kpi"><div class="lab">{label}</div><div class="val">{value}</div>'
                     f'<div class="sub">{sub}</div></div>', unsafe_allow_html=True)

    r = rows.get("revenue")
    kpi(k1, "Revenue (SEC)", fmt_value(r["current"], "usd") if r else "—", f"{fmt_change(r['yoy'], 'usd')} YoY" if r else "Not filed")
    r = rows.get("eps_diluted")
    kpi(k2, "Diluted EPS (GAAP)", fmt_value(r["current"], "per_share") if r else "—", f"{fmt_change(r['yoy'], 'usd')} YoY" if r else "—")
    cs = fc.get("credibility_score")
    kpi(k3, "Management credibility", f"{cs}/100" if cs is not None else "—",
        f"{len(fc.get('checks', []))} claims fact-checked")
    ts = tone.get("overall_score")
    kpi(k4, "Tone", tone.get("confidence_label", "—"), f"Sentiment {ts:+.2f}" if isinstance(ts, (int, float)) else "—")
    st.write("")

    if snap.get("note"):
        st.markdown(f'<div class="note">⚠️ {html.escape(snap["note"])}</div>', unsafe_allow_html=True)

    tabs = st.tabs(["📝 Brief", "📊 Numbers", "🎯 Guidance & KPIs", "🔍 Fact-check", "🧭 Tone", "🎙️ Transcript", "🧠 Agent trace"])

    # --- brief
    with tabs[0]:
        if rep.get("tldr"):
            st.markdown('<div class="tldr"><b>TL;DR</b><ul>' + "".join(f"<li>{html.escape(x)}</li>" for x in rep["tldr"]) +
                        "</ul></div>", unsafe_allow_html=True)
        secs = rep.get("sections", {})
        a, b = st.columns(2)
        for col, keys in ((a, ["results", "guidance", "credibility"]), (b, ["tone", "risks"])):
            with col:
                for k in keys:
                    if secs.get(k):
                        st.markdown(f"##### {k.capitalize()}")
                        st.markdown(secs[k])
        with b:
            if rep.get("watch_next_quarter"):
                st.markdown("##### What to watch next quarter")
                st.markdown("\n".join(f"- {w}" for w in rep["watch_next_quarter"]))
        st.caption("Generated by AI agents from public filings and call transcripts. An analytical summary, not investment advice.")
        st.download_button("Download brief (Markdown)", data=brief_markdown(t, rep, fc, snap),
                           file_name=f"{ticker or 'company'}_earnings_brief.md", mime="text/markdown")

    # --- numbers
    with tabs[1]:
        if not fin.get("quarters"):
            st.info("SEC financial data wasn't available for this company.")
        else:
            q = pd.DataFrame(fin["quarters"]).tail(8)
            q["label"] = pd.to_datetime(q["period_end"]).dt.strftime("%b '%y")
            scale, unit = (1e9, "B") if q["revenue"].max() >= 1e9 else (1e6, "M")
            c1, c2 = st.columns(2)
            fig = go.Figure(go.Bar(x=q["label"], y=q["revenue"] / scale, marker_color=BLUE, marker_cornerradius=4,
                                   hovertemplate="%{x}<br>Revenue $%{y:,.2f}" + unit + "<extra></extra>"))
            if snap.get("period_end") in set(q["period_end"]):
                idx = list(q["period_end"]).index(snap["period_end"])
                fig.data[0].marker.opacity = [1 if i == idx else 0.45 for i in range(len(q))]
            c1.plotly_chart(chart_layout(fig, title=f"Quarterly revenue (${unit})", xaxis=dict(tickangle=0)), use_container_width=True)
            fig2 = go.Figure()
            for k, colr in (("gross_margin", BLUE), ("operating_margin", ORANGE), ("net_margin", AQUA)):
                if k in q and q[k].notna().any():
                    fig2.add_trace(go.Scatter(x=q["label"], y=q[k] * 100, name=LABELS[k], mode="lines+markers",
                                              line=dict(color=colr, width=2), marker=dict(size=8),
                                              hovertemplate="%{y:.1f}%<extra>" + LABELS[k] + "</extra>"))
            c2.plotly_chart(chart_layout(fig2, title="Margins (%)", hovermode="x unified", xaxis=dict(tickangle=0),
                                         legend=dict(orientation="h", y=-0.15)), use_container_width=True)
            if snap.get("available"):
                st.markdown(f"**Reported results — quarter ended {snap['period_end']}** "
                            f"<span class='muted'>· source: SEC EDGAR XBRL (GAAP)</span>", unsafe_allow_html=True)
                df = pd.DataFrame([{"Metric": r["metric"], "This quarter": fmt_value(r["current"], r["kind"]),
                                    "Prior quarter": fmt_value(r["prior_quarter"], r["kind"]),
                                    "QoQ": fmt_change(r["qoq"], r["kind"]),
                                    "Year ago": fmt_value(r["year_ago"], r["kind"]),
                                    "YoY": fmt_change(r["yoy"], r["kind"])} for r in snap["rows"]])
                st.dataframe(df, hide_index=True, use_container_width=True)

    # --- guidance
    with tabs[2]:
        if g.get("headline"):
            st.markdown(f"> {g['headline']}")
        gl = g.get("guidance", [])
        st.markdown("##### Forward guidance")
        if gl:
            def rng(x):
                lo, hi = x.get("low"), x.get("high")
                if lo is None and hi is None:
                    return "—"
                return f"{lo:g}" if hi in (None, lo) else (f"{hi:g}" if lo is None else f"{lo:g} – {hi:g}")
            st.dataframe(pd.DataFrame([{"Metric": x.get("metric"), "Period": x.get("period"), "Range": rng(x),
                                        "Unit": x.get("unit"), "Change": (x.get("direction") or "").capitalize(),
                                        "What they said": x.get("quote")} for x in gl]),
                         hide_index=True, use_container_width=True)
        else:
            st.caption("No explicit forward guidance was given on this call.")
        st.markdown("##### Operating KPIs")
        if g.get("kpis"):
            st.dataframe(pd.DataFrame([{"KPI": x.get("name"), "Value": x.get("value"), "Unit": x.get("unit"),
                                        "Change": x.get("change"), "Quote": x.get("quote")} for x in g["kpis"]]),
                         hide_index=True, use_container_width=True)
        else:
            st.caption("No operating KPIs disclosed.")
        if g.get("strategic_themes"):
            st.markdown("##### Strategic themes")
            cols = st.columns(min(3, len(g["strategic_themes"])))
            for i, th in enumerate(g["strategic_themes"]):
                cols[i % len(cols)].markdown(f'<div class="card"><div class="t">{html.escape(th.get("theme", ""))}</div>'
                                             f'<div class="muted">{html.escape(th.get("detail", ""))}</div></div>',
                                             unsafe_allow_html=True)

    # --- fact check
    with tabs[3]:
        if fc.get("summary"):
            st.markdown(fc["summary"])
        checks = fc.get("checks", [])
        if checks:
            counts = pd.Series([c.get("verdict") for c in checks]).value_counts()
            st.markdown(" ".join(f"{verdict_chip(v)} <b>{n}</b>&nbsp;&nbsp;" for v, n in counts.items()), unsafe_allow_html=True)
            st.write("")
            claims_by_text = {c.get("claim"): c for c in g.get("claims", [])}
            for c in checks:
                src = claims_by_text.get(c.get("claim"), {})
                quote = f'<div class="q">“{html.escape(src["quote"])}” — {html.escape(src.get("speaker", ""))}</div>' if src.get("quote") else ""
                filed = f'<div style="margin-top:6px"><b>Filed:</b> {html.escape(str(c["filed_value"]))}</div>' if c.get("filed_value") else ""
                st.markdown(f'<div class="card"><div style="display:flex;gap:10px;align-items:flex-start">'
                            f'<div class="t" style="flex:1">{html.escape(c.get("claim", ""))}</div>{verdict_chip(c.get("verdict"))}</div>'
                            f'{quote}{filed}<div class="muted" style="margin-top:6px">{html.escape(c.get("explanation", ""))}</div></div>',
                            unsafe_allow_html=True)
        else:
            st.caption("No checkable claims about reported results were made.")

    # --- tone
    with tabs[4]:
        if tone.get("tone_shift"):
            st.markdown(f"**Script vs. live Q&A:** {tone['tone_shift']}")
        c1, c2 = st.columns(2)
        ps, qs = tone.get("prepared_score"), tone.get("qa_score")
        if isinstance(ps, (int, float)) and isinstance(qs, (int, float)):
            fig = go.Figure(go.Bar(x=[qs, ps], y=["Analyst Q&A", "Prepared remarks"], orientation="h",
                                   marker_color=[BLUE if v >= 0 else RED for v in (qs, ps)], marker_cornerradius=4,
                                   text=[f"{qs:+.2f}", f"{ps:+.2f}"], textposition="outside",
                                   hovertemplate="%{y}: %{x:+.2f}<extra></extra>"))
            c1.plotly_chart(chart_layout(fig, 240, title="Sentiment (−1 to +1)", xaxis=dict(range=[-1.1, 1.1])),
                            use_container_width=True)
        lex = tone.get("lexicon")
        if lex:
            fig = go.Figure()
            for name, key, colr in (("Hedging words", "hedge_per_k", ORANGE), ("Confident words", "confident_per_k", BLUE)):
                fig.add_trace(go.Bar(name=name, x=["Prepared remarks", "Analyst Q&A"],
                                     y=[lex["prepared"][key], lex["qa"][key]], marker_color=colr, marker_cornerradius=4,
                                     hovertemplate="%{x}: %{y:.1f} per 1k words<extra>" + name + "</extra>"))
            c2.plotly_chart(chart_layout(fig, 240, title="Language per 1,000 words", barmode="group", bargap=0.35,
                                         bargroupgap=0.08, legend=dict(orientation="h", y=-0.2)), use_container_width=True)
        if tone.get("themes"):
            th = sorted(tone["themes"], key=lambda x: x.get("score", 0))
            fig = go.Figure(go.Bar(x=[x.get("score", 0) for x in th], y=[x.get("theme") for x in th], orientation="h",
                                   marker_color=[BLUE if x.get("score", 0) >= 0 else RED for x in th], marker_cornerradius=4,
                                   customdata=[x.get("note", "") for x in th],
                                   hovertemplate="<b>%{y}</b> %{x:+.2f}<br>%{customdata}<extra></extra>"))
            st.plotly_chart(chart_layout(fig, 60 + 38 * len(th), title="Sentiment by theme", xaxis=dict(range=[-1.05, 1.05])),
                            use_container_width=True)
        a, b = st.columns(2)
        with a:
            st.markdown("##### 🚩 Red flags")
            for f_ in tone.get("red_flags", []) or [{"flag": "None flagged"}]:
                st.markdown(f'<div class="card"><div class="t">{html.escape(f_.get("flag", ""))}</div>'
                            + (f'<div class="q">“{html.escape(f_["quote"])}”</div>' if f_.get("quote") else "") + "</div>",
                            unsafe_allow_html=True)
            st.markdown("##### 🙊 Evasive answers")
            for e in tone.get("evasive_answers", []) or [{"topic": "None flagged"}]:
                st.markdown(f'<div class="card"><div class="t">{html.escape(e.get("topic", ""))}'
                            f'<span class="muted"> · {html.escape(e.get("analyst", "") or "")}</span></div>'
                            f'<div class="muted">{html.escape(e.get("why", "") or "")}</div>'
                            + (f'<div class="q">“{html.escape(e["quote"])}”</div>' if e.get("quote") else "") + "</div>",
                            unsafe_allow_html=True)
        with b:
            st.markdown("##### ✅ Green flags")
            for f_ in tone.get("green_flags", []) or [{"flag": "None flagged"}]:
                st.markdown(f'<div class="card"><div class="t">{html.escape(f_.get("flag", ""))}</div>'
                            + (f'<div class="q">“{html.escape(f_["quote"])}”</div>' if f_.get("quote") else "") + "</div>",
                            unsafe_allow_html=True)

    # --- transcript
    with tabs[5]:
        st.caption(f"{t.get('word_count', 0):,} words · source: {t.get('source')} · "
                   f"{len(t.get('participants', []))} participants · {len(t.get('analyst_questions', []))} analyst questions")
        if t.get("participants"):
            st.dataframe(pd.DataFrame(t["participants"]), hide_index=True, use_container_width=True)
        if t.get("analyst_questions"):
            st.markdown("##### Analyst questions")
            st.dataframe(pd.DataFrame(t["analyst_questions"]), hide_index=True, use_container_width=True)
        with st.expander("Prepared remarks"):
            st.text(t.get("prepared", "")[:60000])
        with st.expander("Analyst Q&A"):
            st.text(t.get("qa", "")[:60000] or "No Q&A section detected.")

    # --- trace
    with tabs[6]:
        st.markdown("Every agent's handoff, exactly as the next agent received it.")
        st.markdown("\n\n".join(st.session_state.get("log", [])))
        for k in ("transcript", "financials", "guidance", "tone", "factcheck", "report"):
            if ctx.get(k) is not None:
                with st.expander(f"Output: `{k}`"):
                    data = dict(ctx[k]) if isinstance(ctx[k], dict) else ctx[k]
                    if k == "transcript":
                        data = {kk: (v[:1500] + "…" if isinstance(v, str) and len(v) > 1500 else v) for kk, v in data.items()}
                    st.json(data, expanded=False)


def brief_markdown(t, rep, fc, snap) -> str:
    out = [f"# {t.get('company')} — {t.get('fiscal_period')} earnings call brief", "",
           f"**Signal:** {rep.get('signal')} — {rep.get('signal_reason', '')}", ""]
    out += ["## TL;DR"] + [f"- {x}" for x in rep.get("tldr", [])] + [""]
    for k, v in rep.get("sections", {}).items():
        out += [f"## {k.capitalize()}", v, ""]
    if fc.get("checks"):
        out += ["## Fact-check", "| Claim | Verdict | Filed |", "|---|---|---|"]
        out += [f"| {c.get('claim')} | {c.get('verdict')} | {c.get('filed_value') or ''} |" for c in fc["checks"]] + [""]
    out += ["## What to watch next quarter"] + [f"- {w}" for w in rep.get("watch_next_quarter", [])]
    out += ["", "_Generated by EarningsLens from SEC EDGAR filings and the call transcript. Not investment advice._"]
    return "\n".join(out)


if "result" in st.session_state:
    show_results(st.session_state["result"])
else:
    st.write("")
    st.markdown("#### Meet the agents")
    cols = st.columns(3)
    blurbs = [
        ("🎙️", "Transcript Agent", "Fetches the call and separates scripted remarks from live analyst Q&A."),
        ("📊", "Financials Agent", "Pulls reported GAAP results from SEC EDGAR — the ground truth."),
        ("🎯", "Guidance & KPI Agent", "Extracts every forward target, KPI and checkable claim."),
        ("🧭", "Tone Agent", "Scores sentiment and flags hedging and dodged questions."),
        ("🔍", "Fact-Check Agent", "Tests management's claims against what was actually filed."),
        ("📝", "Report Agent", "Writes the final investor brief."),
    ]
    for i, (ic, nm, d) in enumerate(blurbs):
        cols[i % 3].markdown(f'<div class="card"><div class="t">{ic} {nm}</div><div class="muted">{d}</div></div>',
                             unsafe_allow_html=True)
