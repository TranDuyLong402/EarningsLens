# EarningsLens: a multi-agent earnings call analyzer

**What did management say, and was it true?**

EarningsLens takes a stock ticker, pulls the company's latest earnings call and its SEC filings, and uses six specialized AI agents to write an investor brief. Its signature feature is that it **fact-checks management's claims against the numbers the company actually filed with the SEC.**

> BNAN 420 · Fall 2026 · Final Project B: Build an Agentic AI Product

---

## The agents

| # | Agent | Role | Reads | Hands off |
|---|---|---|---|---|
| – | 🧠 **Orchestrator** | Validates the ticker, runs agents in dependency stages (in parallel within a stage), passes each agent only the data it declares, and isolates failures | user input | shared context |
| 1 | 🎙️ **Transcript Agent** | Fetches the call (roic.ai or user upload), identifies speakers, and splits **prepared remarks vs. analyst Q&A** | ticker | `transcript` |
| 2 | 📊 **Financials Agent** | Pulls GAAP results from **SEC EDGAR XBRL** and builds a 12-quarter table with margins, FCF, and growth. *No LLM, deterministic ground truth.* | ticker | `financials` |
| 3 | 🎯 **Guidance & KPI Agent** | Extracts forward guidance, operating KPIs and **checkable claims**, each with a verbatim quote | transcript | `guidance` |
| 4 | 🧭 **Tone Agent** | Hybrid: a hedging/confidence lexicon count plus LLM sentiment by theme, **script-vs-Q&A tone shift**, and evasive answers | transcript | `tone` |
| 5 | 🔍 **Fact-Check Agent** | Python builds an evidence sheet from filings. The LLM rules each claim *Supported / Partially / Contradicted / Non-GAAP / Unverifiable* and gives a credibility score | guidance + financials | `factcheck` |
| 6 | 📝 **Report Agent** | Synthesizes everything into the brief: signal, TL;DR, results, guidance, credibility, tone, risks, and what to watch | all of the above | `report` |

**Execution order:** `[Transcript ‖ Financials] → [Guidance ‖ Tone] → Fact-Check → Report`

**Why it's multi-agent and not one prompt:**
- Each agent has a narrow job and its own prompt and output schema.
- Independent agents run in parallel.
- The Financials Agent supplies hard numbers that the LLM agents can't make up.
- If one agent fails (for example, SEC is down), the orchestrator degrades the report instead of crashing.

The whole run is visible live in the UI.

---

## Run it locally (about 5 minutes)

**1. Requirements:** Python 3.10+

```bash
git clone <your-repo-url> earningslens
cd earningslens
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

**2. Get keys**

| Key | Where | Cost |
|---|---|---|
| `ANTHROPIC_API_KEY` | console.anthropic.com | Pay-as-you-go, roughly a few cents per analysis. *Or use `GEMINI_API_KEY` from aistudio.google.com, which has a free tier.* |
| `ROIC_API_KEY` | roic.ai, sign up for an API key | Free. Covers the latest 2 calls per company. |
| `SEC_USER_AGENT` | Your name + email, e.g. `EarningsLens you@school.edu` | Free. SEC requires apps to identify themselves. |

**3. Add the keys** by copying `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` and filling it in. You can also paste the keys into the app's sidebar instead.

**4. Launch**

```bash
streamlit run app.py
```

Open http://localhost:8501, type a ticker (e.g. `NVDA`, `AAPL`, `COST`) and click **Analyze call**. A run takes about 45–90 seconds.

**No roic.ai key?** Choose **Upload / paste** and drop in any transcript (.txt or .pdf). The SEC fact-checking still works.

---

## Deploy (public URL for grading)

1. Push this folder to a GitHub repo. `secrets.toml` is git-ignored, so keys don't leak.
2. Go to share.streamlit.io, choose **New app**, pick the repo, and set the main file to `app.py`.
3. Under **Advanced settings → Secrets**, paste the contents of your `secrets.toml`.
4. Deploy, then share the URL.

---

## Project structure

```
earningslens/
├── app.py                     # Streamlit interface (input, live pipeline panel, results tabs)
├── core/
│   ├── orchestrator.py        # stages, parallelism, context handoffs, failure isolation, event stream
│   └── llm.py                 # one wrapper for Claude / Gemini with JSON parsing + repair
├── agents/
│   ├── base.py                # agent contract: name, role, reads, writes, requires
│   ├── transcript_agent.py
│   ├── financials_agent.py    # + snapshot(): matches the call's quarter to SEC periods
│   ├── guidance_agent.py
│   ├── tone_agent.py
│   ├── factcheck_agent.py
│   └── report_agent.py
├── data_sources/
│   ├── sec_edgar.py           # EDGAR client + XBRL → clean quarterly series
│   └── roic.py                # roic.ai transcript client
├── ui/styles.py
├── tests/
│   ├── test_pipeline.py       # offline tests (fake HTTP + fake LLM): `pytest -q`
│   └── ui_fake_run.py         # layout smoke test with fake data, never used by the real app
└── docs/architecture.pdf      # one-page architecture diagram
```

---

## Data notes and known limitations

- **Real data only.** Transcripts come from roic.ai (or the user's upload). Financials come from SEC EDGAR's official XBRL API. Nothing in the app is hardcoded or simulated.
- **Q4 numbers are derived.** Companies file Q4 inside the annual 10-K, so Q4 = annual minus nine-month YTD. The same applies to YTD cash-flow lines. Q4 EPS derived this way is a close approximation, because share counts change during the year.
- **Timing.** The call usually happens before the 10-Q is filed. If the quarter isn't on EDGAR yet, the app says so, uses the latest filed quarter for context, and marks claims about the new quarter *Unverifiable* rather than guessing.
- **GAAP vs. non-GAAP.** Management often quotes "adjusted" numbers. Filings are GAAP, so those claims are labeled *Non-GAAP*, with the GAAP figure shown for contrast.
- Output is an analytical summary, **not investment advice.**

## Tests

```bash
pytest -q                               # pipeline logic, handoffs, failure isolation, Q4 derivation
streamlit run tests/ui_fake_run.py      # UI layout check with fake data (no keys needed)
```

---

*Built with Claude Code (vibe coded). Team role: product owner and architect.*
