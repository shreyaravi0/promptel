# PromptOpt: Setup Instructions

Step-by-step setup for macOS, Linux and Windows. Budget about 15 minutes.

## 0. What you need

| Requirement | Check with | Notes |
|---|---|---|
| Python 3.10+ | `python3 --version` | 3.11 or 3.12 recommended |
| PostgreSQL 14+ | `psql --version` | Or Docker (Option B in step 2) |
| An LLM API key | n/a | Groq, OpenAI, Gemini, or a local Ollama model (step 4) |

## 1. Create the Python environment

From the project folder (the one containing `config.py`):

```bash
cd PromptOpt
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Always run the app with the venv active, and start Streamlit as
`python -m streamlit ...` (see step 6). Running a global `streamlit`
causes `ModuleNotFoundError: No module named 'pydantic'`.

## 2. Create the sample database

Pick **one** option.

### Option A: Local PostgreSQL (e.g. Homebrew on macOS)

Connect as your own OS user. The `postgres` role may not exist on Homebrew
installs, so use `-d postgres` for the first connection:

```bash
createdb promptopt_sample
psql -d promptopt_sample -f database/init.sql
```

If you get `role "postgres" does not exist`, use your own username
(`whoami`) with `-U`. If you get `database "<you>" does not exist`, add
`-d postgres`.

### Option B: Docker

```bash
docker compose up -d
```

This starts PostgreSQL 16 with `promptopt_sample` loaded, on port 5432,
with fixed memory settings so benchmarks are consistent. It cannot
start if another PostgreSQL is already using port 5432.
To reload from scratch: `docker compose down -v && docker compose up -d`.

### Verify

```bash
psql -d promptopt_sample -c "select count(*) from orders;"    # expect 50000
```

Expected row counts: supplier 200, product 1,000, customer 5,000,
orders 50,000, lineitem 160,000. `init.sql` also creates a read-only
role `promptopt_ro` (password `promptopt_ro`) that the app uses.

## 3. Create your `.env`

```bash
cp .env.example .env
```

The database section works unchanged for the sample database:

```
PROMPTOPT_DB_HOST=localhost
PROMPTOPT_DB_PORT=5432
PROMPTOPT_DB_NAME=promptopt_sample
PROMPTOPT_DB_USER=promptopt_ro
PROMPTOPT_DB_PASSWORD=promptopt_ro
```

Rules for `.env`: no spaces around `=`, no quotes needed, and **never
commit or paste it anywhere** (it is in `.gitignore`).
If a key ever leaks, revoke it at the provider and create a new one.

## 4. Configure an LLM (choose one)

Set these in `.env`. The provider stays `openai` for every option below,
because they all use the OpenAI-compatible API.

### Groq (free tier, used for the reported experiments)

```
PROMPTOPT_LLM_PROVIDER=openai
PROMPTOPT_LLM_MODEL=openai/gpt-oss-120b
PROMPTOPT_LLM_API_KEY=<your Groq key>
PROMPTOPT_LLM_BASE_URL=https://api.groq.com/openai/v1
PROMPTOPT_LLM_TEMPERATURE=0.0
```

Key from console.groq.com. The free on-demand tier allows about
8,000 tokens per minute, so heavy runs may hit a 429 (the app retries).

### OpenAI

```
PROMPTOPT_LLM_MODEL=gpt-4o-mini
PROMPTOPT_LLM_API_KEY=<your OpenAI key>
PROMPTOPT_LLM_BASE_URL=
```

Needs billing credit; a 429 "insufficient quota" error means no credit.

### Google Gemini

```
PROMPTOPT_LLM_MODEL=gemini-flash-latest
PROMPTOPT_LLM_API_KEY=<AI Studio key starting with AIza>
PROMPTOPT_LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
```

Use a key from Google AI Studio. The base URL must end at `/openai/`, not
a `generateContent` URL. If you see 503 or timeout errors, the model is
overloaded: retry, or switch to another model name.

### Ollama (free, fully local)

```bash
ollama pull llama3.1
```

```
PROMPTOPT_LLM_MODEL=llama3.1
PROMPTOPT_LLM_API_KEY=ollama
PROMPTOPT_LLM_BASE_URL=http://localhost:11434/v1
```

Slower, and rewrites from small local models are usually lower quality.

## 5. Run the tests (optional, 1 minute)

```bash
pytest tests/ -v
```

All tests should pass. They need no LLM key; the database tests need
step 2 done.

## 6. Start the app

```bash
python -m streamlit run frontend/app.py
```

Open http://localhost:8501.

First checks, on the **Settings** page:
1. **Database** shows *connected*.
2. Click **Test LLM**. It should return a short reply.

If either fails, see the troubleshooting table below.

## 7. Your first optimization

1. Open the **Optimizer** page.
2. Paste a query. Ready-made examples are in `experiments/sample_queries.sql`.
   Use one that **returns rows**: the semantic check is only meaningful
   when the result set is not empty. For example:

   ```sql
   SELECT c.c_name, c.c_phone
   FROM customer c
   WHERE EXISTS (SELECT 1 FROM orders o
                 WHERE o.o_custkey = c.c_custkey
                   AND o.o_totalprice > 100000)
   ORDER BY c.c_name;
   ```
3. Choose a mode: **adaptive** (recommended), or one strategy.
4. Click **Optimise**. You get the original and the best candidate,
   the validation results, benchmark timings and the execution plans.
5. Use **Strategy Comparison** to run several strategies on one baseline
   and **Experiments** / **Research Analytics** to review and export
   past runs.

Results are stored in `experiments/promptopt.sqlite`. Delete that file
to start with a clean history.

## 8. Reading results correctly

- Timings of a few milliseconds are noisy. Check the baseline CV (variation)
  in the results before believing an improvement.
- If the "best" candidate is identical to the original SQL, the reported
  gain is timing noise.
- Raise `PROMPTOPT_BENCHMARK_REPETITIONS` (e.g. to 15) for steadier numbers.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `ModuleNotFoundError: pydantic` | Streamlit started outside the venv. Activate it and use `python -m streamlit run ...` |
| `role "postgres" does not exist` | Use your own OS username with `-U`, or `-d postgres` |
| `database "<user>" does not exist` | Add `-d postgres` to `psql`, or create `promptopt_sample` with `createdb` |
| Connection refused on 5432 | PostgreSQL is not running. Start it (`brew services start postgresql`, or `docker compose up -d`) |
| Settings page says DB not connected | Check the `PROMPTOPT_DB_*` values and that `init.sql` ran without errors |
| 429 / insufficient quota | No API credit or rate limit. Use Groq or Ollama, or wait and retry |
| 404 on Gemini | Wrong model name or base URL (see step 4) |
| 400 "API key not valid" | Wrong key type or stray spaces in `.env`. No space after `=` |
| 503 / timeout | Provider overloaded. Retry, or raise `PROMPTOPT_LLM_TIMEOUT_S` |
| `ValidationError ... max_tokens` | Use `PROMPTOPT_LLM_MAX_TOKENS` of 64 or more |
| Changes to `.env` not applied | Stop Streamlit (Ctrl+C) and start it again |
| `column ... does not exist` in your own query | Use the sample schema column names, e.g. `o_custkey`, not `customer_id` |

## Project layout (quick map)

```
config.py            settings loaded from .env
backend/analyzer     SQL parsing and complexity scoring
backend/prompting    prompt strategies and adaptive selector
backend/llm          LLM provider and candidate generator
backend/validation   safety, syntax and semantic checks
backend/benchmarking EXPLAIN ANALYZE runner
backend/optimizer    feedback loop and experiment storage
frontend/            Streamlit dashboard (7 pages)
database/init.sql    sample PostgreSQL data and read-only role
experiments/         sample queries and the SQLite results file
tests/               pytest suite
```

## Using your own database

Create a read-only role, grant it `SELECT`, and point the `PROMPTOPT_DB_*`
variables at it. PromptOpt only runs SELECT queries, inside read-only
transactions with a 30 s timeout, but a read-only role is the real safeguard.
Use a copy or replica for benchmarking, not a busy production server.