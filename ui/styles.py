CSS = """
<style>
:root {
  --ink: #14213d; --ink-2: #4a5568; --ink-3: #8a94a6; --line: #e6e9ef; --bg-soft: #f6f8fb;
  --accent: #257de0; --good: #0aac23; --warn: #fbb315; --serious: #f18a59; --crit: #dc3c3d;
}
.block-container { padding-top: 2.2rem; max-width: 1240px; }
#MainMenu, footer { visibility: hidden; }

.hero { padding: 6px 0 18px 0; }
.hero .brand { font-size: 13px; letter-spacing: .14em; text-transform: uppercase; color: var(--accent); font-weight: 700; }
.hero h1 { font-size: 40px; line-height: 1.1; margin: 6px 0 8px 0; color: var(--ink); font-weight: 800; letter-spacing: -.02em; }
.hero p { color: var(--ink-2); font-size: 17px; max-width: 760px; margin: 0; }

/* pipeline */
.pipe { display: flex; align-items: stretch; gap: 10px; margin: 6px 0 4px 0; }
.stage { display: flex; flex-direction: column; gap: 10px; flex: 1; min-width: 0; }
.arrow { display: flex; align-items: center; color: var(--ink-3); font-size: 18px; }
.agent { border: 1px solid var(--line); border-radius: 12px; padding: 11px 12px; background: #fff; transition: all .2s; min-height: 112px; }
.agent .top { display: flex; align-items: center; gap: 8px; }
.agent .icon { font-size: 18px; }
.agent .nm { font-weight: 700; font-size: 13.5px; color: var(--ink); line-height: 1.2; }
.agent .st { display: inline-block; margin-top: 7px; font-size: 11px; font-weight: 700; padding: 2px 8px; border-radius: 999px; background: var(--bg-soft); color: var(--ink-3); white-space: nowrap; }
.agent .msg { font-size: 12px; color: var(--ink-2); margin-top: 7px; line-height: 1.35; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.agent.running { border-color: var(--accent); box-shadow: 0 0 0 3px rgba(37,125,224,.12); }
.agent.running .st { background: rgba(37,125,224,.12); color: var(--accent); }
.agent.done .st { background: rgba(10,172,35,.12); color: #087a1a; }
.agent.error { border-color: var(--crit); }
.agent.error .st { background: rgba(220,60,61,.12); color: var(--crit); }
.agent.skipped { opacity: .55; }
.pulse { display:inline-block; width:7px; height:7px; border-radius:50%; background: var(--accent); margin-right:5px; animation: p 1s infinite; }
@keyframes p { 0%{opacity:1} 50%{opacity:.25} 100%{opacity:1} }

/* result header */
.rhead { display:flex; gap:16px; align-items:center; flex-wrap: wrap; }
.rhead .co { font-size: 26px; font-weight: 800; color: var(--ink); letter-spacing: -.01em; }
.rhead .per { color: var(--ink-2); font-size: 15px; }
.badge { display:inline-flex; align-items:center; gap:6px; font-weight:700; font-size:13px; padding:5px 12px; border-radius:999px; }
.b-pos { background: rgba(10,172,35,.12); color:#087a1a; }
.b-mix { background: rgba(251,179,21,.18); color:#8a5b00; }
.b-neg { background: rgba(220,60,61,.12); color: var(--crit); }

.kpi { border:1px solid var(--line); border-radius:12px; padding:14px 16px; background:#fff; height:100%; }
.kpi .lab { font-size:12px; color: var(--ink-3); text-transform:uppercase; letter-spacing:.06em; font-weight:700; }
.kpi .val { font-size:28px; font-weight:800; color: var(--ink); margin-top:2px; }
.kpi .sub { font-size:13px; color: var(--ink-2); }

.tldr { background: var(--bg-soft); border-radius: 12px; padding: 14px 18px; margin: 4px 0 10px 0; }
.tldr li { margin: 4px 0; color: var(--ink); }

.verdict { display:inline-block; font-size:12px; font-weight:700; padding:3px 10px; border-radius:999px; white-space:nowrap; }
.v-sup { background: rgba(10,172,35,.12); color:#087a1a; }
.v-par { background: rgba(251,179,21,.2); color:#8a5b00; }
.v-con { background: rgba(220,60,61,.12); color: var(--crit); }
.v-ng  { background: #eef1f6; color: var(--ink-2); }
.card { border:1px solid var(--line); border-radius:12px; padding:14px 16px; margin-bottom:10px; background:#fff; }
.card .q { color: var(--ink-3); font-size: 13px; font-style: italic; margin-top: 6px; }
.card .t { font-weight: 700; color: var(--ink); }
.muted { color: var(--ink-3); font-size: 13px; }
.note { border-left: 3px solid var(--warn); background: #fffaf0; padding: 10px 14px; border-radius: 6px; color: var(--ink-2); font-size: 14px; margin: 6px 0 12px 0; }
</style>
"""
