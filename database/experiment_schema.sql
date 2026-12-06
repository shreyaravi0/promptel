-- PromptOpt experiment store (SQLite). Applied automatically by ExperimentManager.

CREATE TABLE IF NOT EXISTS experiments (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    run_group_id         TEXT,                -- groups runs of one comparison/workload batch
    created_at           TEXT NOT NULL,
    query_label          TEXT,
    query_hash           TEXT NOT NULL,       -- stable id of the normalised original SQL
    original_sql         TEXT NOT NULL,
    mode                 TEXT NOT NULL,       -- adaptive | zero_shot | few_shot | ...
    objective            TEXT NOT NULL,
    complexity           TEXT,
    complexity_score     INTEGER,
    features_json        TEXT,
    db_name              TEXT,
    llm_provider         TEXT,
    llm_model            TEXT,
    max_iterations       INTEGER,
    iterations_used      INTEGER,
    llm_calls            INTEGER DEFAULT 0,
    llm_requests         INTEGER DEFAULT 0,
    prompt_tokens        INTEGER DEFAULT 0,
    completion_tokens    INTEGER DEFAULT 0,
    total_tokens         INTEGER DEFAULT 0,
    candidates_generated INTEGER DEFAULT 0,
    candidates_syntax_ok INTEGER DEFAULT 0,
    candidates_semantic_pass INTEGER DEFAULT 0,
    original_median_ms   REAL,
    original_cv          REAL,
    original_est_cost    REAL,
    final_sql            TEXT,
    final_is_original    INTEGER DEFAULT 1,
    final_median_ms      REAL,
    final_est_cost       REAL,
    improvement_pct      REAL,
    success              INTEGER DEFAULT 0,   -- verified improvement >= success threshold
    selection_reason     TEXT,
    status               TEXT,                -- completed | failed
    error                TEXT,
    original_plan_json   TEXT,
    final_plan_json      TEXT,
    history_json         TEXT,
    settings_json        TEXT
);

CREATE INDEX IF NOT EXISTS idx_experiments_hash ON experiments (query_hash);
CREATE INDEX IF NOT EXISTS idx_experiments_mode ON experiments (mode);

CREATE TABLE IF NOT EXISTS candidates (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    experiment_id     INTEGER NOT NULL REFERENCES experiments (id) ON DELETE CASCADE,
    iteration         INTEGER,
    strategy          TEXT,
    sql               TEXT,
    explanation       TEXT,
    safety_status     TEXT,
    syntax_status     TEXT,
    semantic_status   TEXT,
    semantic_detail   TEXT,
    benchmark_status  TEXT,
    median_ms         REAL,
    cv                REAL,
    est_cost          REAL,
    shared_hit        INTEGER,
    shared_read       INTEGER,
    improvement_pct   REAL,
    eligible          INTEGER DEFAULT 0,
    selected          INTEGER DEFAULT 0,
    error             TEXT,
    benchmark_json    TEXT,
    plan_json         TEXT
);

CREATE INDEX IF NOT EXISTS idx_candidates_exp ON candidates (experiment_id);

CREATE TABLE IF NOT EXISTS strategy_decisions (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    experiment_id     INTEGER NOT NULL REFERENCES experiments (id) ON DELETE CASCADE,
    iteration         INTEGER,
    strategy          TEXT,
    rule              TEXT,
    reason            TEXT,
    influencing_features TEXT,
    produced_valid    INTEGER,
    improved          INTEGER
);

CREATE INDEX IF NOT EXISTS idx_decisions_exp ON strategy_decisions (experiment_id);
