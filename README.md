# EarningsLens: a multi-agent earnings call analyzer

**What did management say, and was it true?**

EarningsLens takes a stock ticker, pulls the company's latest earnings call and its SEC filings, and uses six specialized agents (five AI, one deterministic) to write an investor brief. Its signature feature is that it **fact-checks management's claims against the numbers the company actually filed with the SEC.**

> BNAN 420 · Fall 2026 · Final Project B: Build an Agentic AI Product

- **Live app:** https://tranduylong402-earningslens-app-bfvpmk.streamlit.app/
- **Source:** https://github.com/TranDuyLong402/EarningsLens
- **Demo video:** https://youtu.be/hAl9SWlwBIk (2:51, a full run on Microsoft)
- **Team:** Tran Tran, Long Tran, Andrei Sim, Hugh Findlay (BNAN 420 Team 3)

## The problem

An earnings call runs to 10,000 words or more, and management chooses which numbers to stress. A retail investor or a student analyst has neither the time to read it all nor an easy way to check what was said against what was filed. EarningsLens does both in a minute or two. It reads the call, pulls the company's own SEC filings, and shows claim by claim which statements the filed numbers support, which they contradict, and which cannot be checked.

---

## The agents

| # | Agent | Role | Reads | Hands off |
|---|---|---|---|---|
|  | **Orchestrator** | Validates the ticker, runs agents in dependency stages (in parallel within a stage), passes each agent only the data it declares, and isolates failures | user input | shared context |
| 1 | **Transcript Agent** | Fetches the call (roic.ai or user upload), identifies speakers, and splits **prepared remarks vs. analyst Q&A** | ticker | `transcript` |
| 2 | **Financials Agent** | Pulls GAAP results from **SEC EDGAR XBRL** and builds a 12-quarter table with margins, FCF, and growth. *No LLM, deterministic ground truth.* | ticker | `financials` |
| 3 | **Guidance & KPI Agent** | Extracts forward guidance, operating KPIs and **checkable claims**, each with a verbatim quote | transcript | `guidance` |
| 4 | **Tone Agent** | Hybrid: a hedging/confidence lexicon count plus LLM sentiment by theme, **script-vs-Q&A tone shift**, and evasive answers | transcript | `tone` |
| 5 | **Fact-Check Agent** | Python builds an evidence sheet from filings. The LLM rules each claim *Supported / Partially / Contradicted / Non-GAAP / Unverifiable* and Python works out a credibility score from those verdicts | guidance + financials | `factcheck` |
| 6 | **Report Agent** | Synthesizes everything into the brief: signal, key points, results, guidance, credibility, tone, risks, and what to watch | all of the above | `report` |

**Execution order:** `[Transcript ‖ Financials] → [Guidance ‖ Tone] → Fact-Check → Report`

**Why it's multi-agent and not one prompt:**
- Each agent has a narrow job, its own prompt, and its own JSON output format.
- Independent agents run in parallel.
- The Financials Agent supplies hard numbers that the LLM agents can't make up.
- If one agent fails (for example, SEC is down), the orchestrator degrades the report instead of crashing.

The whole run is visible live in the UI.

---

## Run it locally (about 5 minutes)

**1. Requirements:** Python 3.12 or newer (the pinned versions of Streamlit, pandas and NumPy need it. Tested on 3.13)

```bash
git clone https://github.com/TranDuyLong402/EarningsLens earningslens
cd earningslens
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

**2. Get keys**

| Key | Where | Cost |
|---|---|---|
| `ANTHROPIC_API_KEY` | console.anthropic.com | Pay-as-you-go, about 8 cents per analysis (measured on a real run, 5 of them for the Fact-Check Agent). Four agents use Claude Haiku 5.5 at high effort, and the Fact-Check Agent uses Claude Sonnet 5.5, because its verdicts are what the app is about. *Or use `GEMINI_API_KEY` from aistudio.google.com, which has a free tier.* |
| `ROIC_API_KEY` | roic.ai, sign up for an API key | Free. Covers the latest 2 calls per company. |
| `SEC_USER_AGENT` | Your name + email, e.g. `EarningsLens you@school.edu` | Free. SEC requires apps to identify themselves. |

**3. Add the keys** by copying `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` and filling it in. With no secrets file, the app shows a settings sidebar where you can paste the keys instead.

**4. Launch**

```bash
streamlit run app.py
```

Open http://localhost:8501, type a ticker (e.g. `MSFT`, `AAPL`, `COST`) and click **Analyze call**. A run takes one to two minutes.

**No roic.ai key?** Choose **Upload / paste** and drop in any transcript (.txt or .pdf). The SEC fact-checking still works.

---

## Deploy (public URL for grading)

1. Push this folder to a GitHub repo. `secrets.toml` is git-ignored, so keys don't leak.
2. Go to share.streamlit.io, choose **New app**, pick the repo, and set the main file to `app.py`.
3. Under **Advanced settings → Secrets**, paste the contents of your `secrets.toml`.
4. Deploy, then share the URL.

**Safeguards on the public app.** Every new analysis spends real API money, so the hosted app:
- asks each visitor to pass a one-time picture captcha before the first run
- hides all settings, so visitors cannot change the model or see keys
- serves a company already analyzed in the last 24 hours from memory, at no cost
- allows 8 new analyses per visit and 30 per day across all visitors (`DAILY_RUN_LIMIT` in secrets).

Set a spend limit on the API key itself as well. That is the hard cap.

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
├── ui/
│   ├── styles.py              # all of the app's CSS
│   ├── icons.py               # one line icon per agent
│   └── captcha.py             # the picture captcha shown once per visit
├── .streamlit/
│   ├── config.toml            # theme
│   └── secrets.toml.example   # copy to secrets.toml and fill in your keys
├── tests/
│   ├── test_pipeline.py       # offline tests (fake HTTP + fake LLM): `pytest -q`
│   └── ui_fake_run.py         # layout smoke test with fake data, never used by the real app
└── docs/architecture.pdf      # one-page architecture diagram
```

---

## Data notes and known limitations

- **Real data only.** Transcripts come from roic.ai (or the user's upload). Financials come from SEC EDGAR's official XBRL API. Nothing in the app is hardcoded or simulated.
- **Q4 numbers are derived.** Companies file Q4 inside the annual 10-K, so Q4 = annual minus nine-month YTD. The same applies to YTD cash-flow lines. Q4 EPS derived this way is a close approximation, because share counts change during the year, so the app labels it an estimate and tells the Fact-Check Agent not to call a small gap a contradiction.
- **Timing.** The call usually happens before the 10-Q is filed. If the quarter isn't on EDGAR yet, the app says so, uses the latest filed quarter for context, and marks claims about the new quarter *Unverifiable* rather than guessing.
- **GAAP vs. non-GAAP.** Management often quotes "adjusted" numbers. Filings are GAAP, so those claims are labeled *Non-GAAP*, with the GAAP figure shown for contrast.
- **US filers only.** Companies that file under international rules (Toyota, TSMC, Novo Nordisk and other foreign listings) have no US GAAP data on EDGAR, so their claims come back *Unverifiable*.
- **Banks and utilities.** Their revenue is read from the totals they file (revenue net of interest expense, and regulated operating revenue). If a company's revenue stops years before its profit figures, the app leaves revenue out and still checks profit, EPS and cash flow.
- **Gross margin.** Several large companies (Amazon, Alphabet, Meta, Walmart, Costco) do not file a gross profit line, so gross margin claims for them cannot be checked.
- **The credibility score is simple arithmetic.** A supported claim counts 1, a partially supported claim counts half and a contradicted claim counts 0, as a share of the claims that could be tested. Claims on adjusted figures and claims the filings cannot settle are left out, so a score can rest on only a few claims. The app shows how many beside it.
- **Transcript service limits.** The free roic.ai plan allows about five requests a minute for the whole app, and a run uses two. When it is busy the app says so and asks you to wait a minute.
- Output is an analytical summary, **not investment advice.**

## Tests

```bash
pytest -q                               # 18 tests: handoffs, failure isolation, Q4 derivation, 16-week quarters, bank revenue
streamlit run tests/ui_fake_run.py      # UI layout check with fake data (no keys needed)
```

---

*Built with Claude Code (vibe coded). Team role: product owner and architect.*
