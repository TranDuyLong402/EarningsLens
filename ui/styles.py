CSS = """
<style>
:root {
  --ink: #14213d; --ink-2: #4a5568; --ink-3: #8a94a6; --line: #e6e9ef; --bg-soft: #f6f8fb;
  --accent: #257de0; --good: #0aac23; --warn: #fbb315; --serious: #f18a59; --crit: #dc3c3d;
}
/* Streamlit Cloud paints a 60px white bar (Fork, GitHub) over the top of the page, so content starts below it */
.block-container { padding-top: 2.75rem; padding-bottom: 2rem; max-width: 1240px; }
#MainMenu, footer { visibility: hidden; }

.hero { padding: 6px 0 18px 0; }
.hero .brand { font-size: 13px; letter-spacing: .14em; text-transform: uppercase; color: var(--accent); font-weight: 700; }
.hero h1 { font-size: 40px; line-height: 1.1; margin: 6px 0 8px 0; color: var(--ink); font-weight: 800; letter-spacing: -.02em; }
.hero p { color: var(--ink-2); font-size: 17px; max-width: 760px; margin: 0; }
.hero.compact { padding: 0; }
.hero.compact h1 { font-size: 24px; margin: 2px 0 0 0; }

/* pipeline */
.pipe { display: flex; align-items: stretch; gap: 10px; margin: 6px 0 4px 0; }
.stage { display: flex; flex-direction: column; justify-content: center; gap: 10px; flex: 1; min-width: 0; }
.arrow { display: flex; align-items: center; color: var(--ink-3); font-size: 18px; }
.agent { border: 1px solid var(--line); border-radius: 12px; padding: 11px 12px; background: #fff; transition: all .2s; min-height: 112px; }
.agent .top { display: flex; align-items: center; gap: 8px; min-width: 0; }
.agent .icon { display: flex; flex-shrink: 0; color: var(--accent); }
.agent .nm { font-weight: 700; font-size: 13.5px; color: var(--ink); line-height: 1.2; min-width: 0; overflow-wrap: anywhere; }
.agent .st { display: inline-block; margin-top: 7px; font-size: 11px; font-weight: 700; padding: 2px 8px; border-radius: 999px; background: var(--bg-soft); color: var(--ink-3); white-space: nowrap; }
.agent .msg { font-size: 12px; color: var(--ink-2); margin-top: 7px; line-height: 1.35; }
/* live log: a fixed-height box that scrolls. Stacking it bottom-up keeps the newest line in view
   as lines arrive, and leaves the reader where they are once they scroll up */
.st-key-livelog { max-height: 230px; overflow-y: auto; flex-direction: column-reverse !important; flex-wrap: nowrap !important;
                  justify-content: flex-start !important; }
.st-key-livelog > * { flex-shrink: 0; }   /* without this the text is squeezed to fit and never scrolls */
.agent.running { border-color: var(--accent); box-shadow: 0 0 0 3px rgba(37,125,224,.12); }
.agent.running .st { background: rgba(37,125,224,.12); color: var(--accent); }
.agent.done .st { background: rgba(37,125,224,.12); color: var(--accent); }   /* blue, because green is kept for good results */
.agent.error { border-color: var(--crit); }
.agent.error .st { background: rgba(220,60,61,.12); color: var(--crit); }
.agent.skipped { opacity: .55; }
.pulse { display:inline-block; width:7px; height:7px; border-radius:50%; background: var(--accent); margin-right:5px; animation: p 1s infinite; }
@keyframes p { 0%{opacity:1} 50%{opacity:.25} 100%{opacity:1} }
/* finished run: one slim line per agent, name on the left and status on the right */
/* "Or try one" above the example buttons: same type as the Ticker and Transcript labels, nudged up to sit level with them */
.exlab { font-size: 14px; line-height: 22.4px; color: var(--ink); position: relative; top: -5px; }
.intro .agent .st { display: none; }   /* nothing has run yet on the landing page, so no status pill */
.pipe.compact .stage { gap: 6px; }
.pipe.compact .agent { min-height: 0; padding: 6px 10px; display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.pipe.compact .agent .nm { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.pipe.compact .agent .st { margin-top: 0; }
.pipe.compact .agent .msg { display: none; }
/* hover card under a slim tile: what the agent does (bold) and what it found */
.pipe.compact .agent { position: relative; }
.tip { display: none; position: absolute; top: calc(100% + 6px); left: 0; z-index: 50; width: max-content; max-width: 300px;
       background: var(--ink); color: #fff; font-size: 12.5px; line-height: 1.4; padding: 9px 11px; border-radius: 8px;
       box-shadow: 0 6px 18px rgba(20,33,61,.18); }
.tip b { display: block; margin-bottom: 3px; }
.agent:hover .tip, .kpi:hover .tip, .verdict:hover .tip, .na:hover .tip { display: block; }
.pipe.compact .stage:last-child .tip { left: auto; right: 0; }
/* the same hover card on the number tiles and verdict labels, reset to plain body text */
.kpi, .verdict, .na { position: relative; }
.kpi .tip, .verdict .tip, .na .tip { font-weight: 400; text-align: left; white-space: normal; }
/* an n/a that explains itself on hover. In the right-hand columns the card opens leftward to stay on screen */
.na { border-bottom: 1px dotted var(--ink-3); cursor: help; }
table.fin:not(.text) td:nth-last-child(-n+3) .na .tip { left: auto; right: 0; }
.kpi .tip { max-width: 100%; }
/* narrow screens: stack the stages top to bottom instead of squeezing seven cards into one row */
@media (max-width: 900px) {
  .pipe { flex-direction: column; }
  .stage { flex-direction: row; }
  .stage .agent { flex: 1; min-height: 0; }
  .arrow { justify-content: center; transform: rotate(90deg); }
}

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
/* credibility donut: a ring whose coloured arc is the score out of 100, with the score in the middle */
.kpi .row { display: flex; align-items: center; gap: 14px; flex: 1; }
.kpi .row .val { font-size: 20px; line-height: 1.2; margin: 0 0 4px; }
.donut { position: relative; width: 104px; height: 104px; flex-shrink: 0; }
.donut svg { display: block; width: 100%; height: 100%; }
.donut circle { fill: none; stroke-width: 3.6; }
.donut .track { stroke: var(--line); }
.donut .good { stroke: var(--good); }
.donut .warn { stroke: var(--warn); }
.donut .crit { stroke: var(--crit); }
.donut span { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center;
              font-size: 28px; font-weight: 800; color: var(--ink); }
/* sparkline along the bottom of a number tile: a light area under a line, with no axes. The dots and the hover
   readout are plain HTML placed over the drawing, because a stretched drawing would squash a circle */
.kpi.tall { min-height: 204px; display: flex; flex-direction: column; }   /* the sparkline is pushed to the bottom edge */
.spw { margin: auto -16px -14px; padding-top: 10px; border-radius: 0 0 11px 11px; overflow: hidden; }
.spw .tf { padding: 0 16px; font-size: 11px; color: var(--ink-3); white-space: nowrap; font-variant-numeric: tabular-nums; }
.spw .plot { position: relative; height: 68px; }
.spw svg { display: block; width: 100%; height: 68px; }
.spw polygon { fill: var(--accent); fill-opacity: .10; }
.spw polyline { fill: none; stroke: var(--accent); stroke-width: 1.6; stroke-linejoin: round; vector-effect: non-scaling-stroke; }
.spw .dot { position: absolute; width: 6px; height: 6px; margin: -3px 0 0 -3px; border-radius: 50%; background: var(--accent); }
.spw .dot.ext { width: 5px; height: 5px; margin: -2.5px 0 0 -2.5px; background: var(--ink-3); }
.spw .hl { position: absolute; font-size: 10px; line-height: 12px; color: var(--ink-3); opacity: 0; transition: opacity .15s; }
.kpi:hover .spw .hl { opacity: 1; }
.spw .hits { position: absolute; inset: 0; display: flex; cursor: crosshair; }   /* one invisible column per quarter */
.spw .hit { flex: 1; }
.spw .hit .dot, .spw .hit em { visibility: hidden; }
.spw .hit:hover .dot, .spw .hit:hover em { visibility: visible; }
.spw .hit em { position: absolute; left: 16px; top: -17px; font-style: normal; font-size: 11px; color: var(--ink-3); white-space: nowrap; }
.spw .hit em b { color: var(--ink); }
.spw:has(.hit:hover) .tf, .spw:has(.hit:hover) .dot.last { visibility: hidden; }

.tldr { background: var(--bg-soft); border-radius: 12px; padding: 14px 18px; margin: 4px 0 0 0; }
.tldr .seclab { margin: 0 0 6px 0; }
/* summary tab: section labels match the number tiles, and every list shares one indent */
.seclab { font-size: 12px; color: var(--ink-3); text-transform: uppercase; letter-spacing: .06em; font-weight: 700; margin: 12px 0 4px 0; }
.seclab .src { text-transform: none; letter-spacing: 0; font-weight: 400; }
/* filed results table under Was it true: names on the left, every number right-aligned in even-width digits */
table.fin { width: 100%; border-collapse: collapse; font-size: 14.5px; color: var(--ink); }
table.fin th, table.fin td { text-align: right; padding: 9px 12px; border: 0 !important; border-bottom: 1px solid var(--line) !important;
                             font-variant-numeric: tabular-nums; }
table.fin th { font-size: 12px; color: var(--ink-3); text-transform: uppercase; letter-spacing: .06em; font-weight: 700; }
/* the header row stays in view while a long table scrolls past. It tucks 4px under Streamlit Cloud's 60px top bar
   so no sliver of the rows shows between the two. The line under it is a shadow because a collapsed border
   does not move with a sticky cell */
table.fin thead th { position: sticky; top: 3.5rem; z-index: 2; background: #fff; border-bottom: 0 !important;
                     box-shadow: inset 0 -1px 0 var(--line); }
table.fin th:first-child, table.fin td:first-child { text-align: left; }
table.fin tbody tr:last-child td { border-bottom: 0 !important; }
table.fin td { vertical-align: top; }
table.fin.text th, table.fin.text td { text-align: left; }   /* tables of words, as under What they said */
/* transcript section: an opened part scrolls inside its own box so the page keeps its length */
.st-key-transcript [data-testid="stExpanderDetails"] { max-height: 340px; overflow-y: auto; }
/* run log under How the agents worked: a timeline. Each step is the wait before it, a dot on the line, the agent, then its message */
.runlog { display: grid; grid-template-columns: max-content 11px max-content 1fr; column-gap: 12px; font-size: 14px; color: var(--ink); }
.runlog > * { padding: 4px 0; }
.runlog em { font-style: normal; font-size: 12.5px; color: var(--ink-3); text-align: right; font-variant-numeric: tabular-nums; }
.runlog i { position: relative; background: linear-gradient(var(--line), var(--line)) center / 2px 100% no-repeat; }
.runlog i::before { content: ""; position: absolute; left: 1px; top: 10px; width: 9px; height: 9px; border-radius: 50%; background: var(--accent); }
.runlog i:first-of-type { background-position: center bottom; background-size: 2px calc(100% - 14px); }   /* the line starts at the first dot */
.runlog i:last-of-type { background-position: center top; background-size: 2px 14px; }                    /* and ends at the last */
.runlog span { color: var(--ink-2); }
.st-key-brief ul { margin: 0 !important; padding-left: 18px !important; }
.st-key-brief li { margin: 4px 0 !important; padding-left: 2px !important; color: var(--ink); }

.verdict { display:inline-block; font-size:12px; font-weight:700; padding:3px 10px; border-radius:999px; white-space:nowrap; }
.chips { display: flex; flex-wrap: wrap; gap: 8px; margin: 2px 0 10px 0; }   /* verdict counts above the claims table */
.v-sup { background: rgba(10,172,35,.12); color:#087a1a; }
.v-par { background: rgba(251,179,21,.2); color:#8a5b00; }
.v-con { background: rgba(220,60,61,.12); color: var(--crit); }
.v-ng  { background: #eef1f6; color: var(--ink-2); }
.card { border:1px solid var(--line); border-radius:12px; padding:14px 16px; margin-bottom:10px; background:#fff; }
.card .q { color: var(--ink-3); font-size: 13px; font-style: italic; margin-top: 6px; }
.card .t { font-weight: 700; color: var(--ink); }
.card .t svg { vertical-align: -3px; margin-right: 7px; color: var(--accent); }
.muted { color: var(--ink-3); font-size: 13px; }
.note { border-left: 3px solid var(--warn); background: #fffaf0; padding: 10px 14px; border-radius: 6px; color: var(--ink-2); font-size: 14px; margin: 6px 0 12px 0; }
</style>
"""
