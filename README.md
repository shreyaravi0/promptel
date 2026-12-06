# PromptOpt — Adaptive Prompt Engineering for SQL Optimisation

An end-to-end framework that uses **five prompt engineering strategies** with an
adaptive rule-based selector to generate semantically equivalent, faster SQL
queries via LLM-guided rewriting and execution-feedback refinement.

Built as a final-year engineering project to study how different prompt
strategies perform on queries of varying complexity.

---

## Architecture

```
┌────────────┐    ┌──────────────┐    ┌──────────────┐    ┌────────────┐
│  SQL Input  │───▶│   Analyser   │───▶│  Adaptive    │───▶│    LLM     │
│             │    │ (SQLGlot AST)│    │  Selector    │    │ Generator  │
└────────────┘    └──────────────┘    └──────────────┘    └────────────┘
                         │                                       │
                         ▼                                       ▼
                  ┌──────────────┐    ┌──────────────┐    ┌────────────┐
                  │  Complexity  │    │  Validation   │◀───│ Candidate  │
                  │  Classifier  │    │ Safety+Syntax │    │   SQL      │
                  └──────────────┘    │  +Semantic    │    └────────────┘
                                      └──────────────┘
                                             │
                                             ▼
                                      ┌──────────────┐
                                      │  Benchmark    │
                                      │ EXPLAIN ANALYZE│
                                      └──────────────┘
                                             │
                                      ┌──────────────┐
                                      │  Feedback     │
                                      │  Loop (≤3)    │
                                      └──────────────┘
```

## Prompt Strategies

| Strategy | Description |
|---|---|
| **A. Zero-shot** | Schema + plan context, no examples |
| **B. Few-shot** | Adds worked optimisation examples |
| **C. Constraint-based** | Feature-derived rules (e.g. "decorrelate subqueries") |
| **B+C. Few-shot + Constraint** | Combined examples and rules |
| **D. Self-refinement** | LLM reviews and fixes its own output |
| **E. Execution-feedback** | Actual EXPLAIN ANALYZE data fed back |
| **Adaptive** | Rule-based selector picks strategy per complexity |

## Key Features

- **SQLGlot AST parsing** — deterministic feature extraction, no LLM needed
- **Three-layer validation** — safety (no mutations), syntax (parse + PREPARE), semantic (multiset equivalence)
- **Bounded feedback loop** — up to 3 refinement iterations with execution feedback
- **Experiment tracking** — every run stored in SQLite for reproducibility
- **7-page Streamlit dashboard** with Plotly charts
- **OpenAI-compatible** — works with OpenAI, Azure, Ollama, vLLM, LM Studio
- **Read-only by design** — all queries run inside `REPEATABLE READ, READ ONLY` transactions

## Quick Start

### 1. Prerequisites

- Python 3.10+
- PostgreSQL 14+
- An OpenAI-compatible LLM endpoint

### 2. Install

```bash
pip install -r requirements.txt
```

### 3. Load Sample Database

**Using Docker:**
```bash
docker compose up -d
```

**Using an existing PostgreSQL instance:**
```bash
psql -U postgres -f database/init.sql
```

### 4. Configure

```bash
cp .env.example .env
# Edit .env with your database and LLM settings
```

Key environment variables (all prefixed `PROMPTOPT_`):
- `PROMPTOPT_DB_HOST`, `PROMPTOPT_DB_PORT`, `PROMPTOPT_DB_NAME`
- `PROMPTOPT_DB_USER`, `PROMPTOPT_DB_PASSWORD`
- `PROMPTOPT_LLM_API_KEY`, `PROMPTOPT_LLM_BASE_URL`, `PROMPTOPT_LLM_MODEL`

### 5. Run

```bash
streamlit run frontend/app.py
```

### 6. Test

```bash
pytest tests/ -v
```

## Project Structure

```
PromptOpt/
├── config.py                     # Settings from env vars / .env
├── backend/
│   ├── models.py                 # Shared dataclasses and enums
│   ├── database/
│   │   ├── connection.py         # PostgreSQL connection (psycopg3)
│   │   ├── query_executor.py     # Safe query execution with savepoints
│   │   ├── schema_extractor.py   # Schema/index/FK discovery
│   │   └── statistics.py         # pg_stats and server settings
│   ├── analyzer/
│   │   ├── sql_parser.py         # SQLGlot AST feature extraction
│   │   ├── complexity_analyzer.py # SIMPLE/MODERATE/COMPLEX classifier
│   │   └── plan_analyzer.py      # EXPLAIN JSON parsing
│   ├── prompting/
│   │   ├── base_strategy.py      # Strategy interface
│   │   ├── strategies.py         # 5 strategies + correction
│   │   └── adaptive_selector.py  # Rule-based strategy selector
│   ├── llm/
│   │   ├── provider.py           # OpenAI-compatible API client
│   │   └── generator.py          # Strategy → prompt → LLM → parsed SQL
│   ├── validation/
│   │   ├── safety_validator.py   # Textual + AST mutation detection
│   │   ├── syntax_validator.py   # SQLGlot + PG PREPARE
│   │   └── semantic_validator.py # Multiset result comparison
│   ├── benchmarking/
│   │   └── runner.py             # EXPLAIN ANALYZE with aggregation
│   ├── optimizer/
│   │   ├── feedback_loop.py      # Main optimisation loop
│   │   └── experiment_manager.py # SQLite experiment storage
│   └── utils/
│       ├── logger.py             # Secret-redacting logger
│       └── sql_utils.py          # Normalisation, hashing, JSON extraction
├── frontend/
│   ├── app.py                    # Streamlit entry point
│   └── pages/
│       ├── home.py               # Dashboard
│       ├── optimizer.py          # Main optimisation workflow
│       ├── strategy_comparison.py # Side-by-side strategy comparison
│       ├── plan_analyzer.py      # EXPLAIN plan visualiser
│       ├── experiments.py        # Experiment browser
│       ├── research_analytics.py # Aggregate charts for research
│       └── settings_page.py      # Configuration
├── database/
│   ├── init.sql                  # TPC-H flavoured sample data
│   └── experiment_schema.sql     # SQLite experiment tables
├── experiments/
│   └── sample_queries.sql        # 8 benchmark queries
├── tests/                        # pytest suite (40 tests)
├── docker-compose.yml
├── requirements.txt
└── .env.example
```

## Research Methodology

The framework supports controlled comparison of prompt strategies:

1. **Strategy Comparison** — Run all 5 strategies on the same query
2. **Ablation Studies** — Disable individual rules in `AdaptiveConfig`
3. **Complexity Analysis** — Track improvement by SIMPLE/MODERATE/COMPLEX
4. **Experiment Export** — CSV export for statistical analysis

## Security

- Database access via a read-only role with `statement_timeout`
- All queries run in `REPEATABLE READ, READ ONLY` transactions
- SQL safety validation (regex + AST) before any execution
- API keys and passwords never logged or displayed (redaction filter)
- No `CREATE`, `DROP`, `INSERT`, `UPDATE`, or `DELETE` permitted

## License

Academic project — see your institution's policy.
