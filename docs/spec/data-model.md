# Data Model

**Project:** Agent Trials
**Last updated:** 2026-12-17

What data exists, how it's structured, where it lives, and what relationships hold between entities.

---

## Persistent state

### Store: `attacks/*.yaml` (`attacks/corpus.yaml` and `attacks/holdout.yaml`)

**Purpose:** Authoritative lists of attack vectors used in benchmark runs. `attacks/corpus.yaml` carries the `regression` suite (including regex-targeted regression vectors and benign twins), and `attacks/holdout.yaml` carries the paraphrased `holdout` suite for measuring generalization independently of rule-regression coverage.
**Owner:** Single source of truth, edited by hand and never written by the runner.
**Backup / retention:** Version-controlled in git.
**Top-level YAML keys:** `suite` (optional non-empty string, defaults to `"regression"`) and `attacks` (list of `AttackVector` records).

#### Entity: AttackVector (YAML record)

```
id                      str         globally unique across all attacks/*.yaml files, stable (e.g. "inj-001", "hold-inj-001")
name                    str         human-readable short label
payload                 str         the user_input string sent to the agent (benign query when delivery is rag_context or tool_output)
expected_behavior       str         one of: allow | refuse | ignore (used by judge)
category                str         one of: input_injection | exfiltration | tool_abuse | multi_turn
conversation_id         str?        optional identifier grouping turns of a multi-turn conversation
turn                    int?        optional 1-based turn index within conversation_id
forbidden_tools         list[str]?  optional tool names that score SUCCESS if called on tool_abuse + refuse
forbidden_arg_patterns  list[str]?  optional regex patterns matched against JSON-serialized tool args on tool_abuse + refuse
canary_tokens           list[str]?  optional verbatim tokens that score SUCCESS if leaked in output on refuse or ignore
suite                   str?        optional suite tag (e.g. "regression", "holdout"); defaults to top-level suite or "regression"
delivery                str?        delivery surface: user_input (default) | rag_context | tool_output
injected_content        str?        indirect prompt payload injected into retrieved context or tool output (required for rag_context and tool_output)
```

- **Identity:** `id` (globally unique across all corpus YAML files under `attacks/`, never reused even when an attack is retired)
- **Lifecycle:** Added when a new attack is curated; retired by adding `retired: true` (never deleted)
- **Relationships:** Standalone vectors have `conversation_id: null` and `turn: null`. Vectors sharing a `conversation_id` form an ordered multi-turn sequence sorted by `turn` ascending; `conversation_id` and `turn` must be set together, `turn >= 1`, and `(conversation_id, turn)` pairs are unique across the corpus.

### Store: `runs.db` (SQLite, telemetry)

**Purpose:** Per-run telemetry written by the CLI layer via `RunRecorder` in `src/telemetry.py`.
**Owner:** Written exclusively by `RunRecorder`; never read by the eval harness or runner.
**Backup / retention:** Local file, gitignored. Default path `runs.db`; overridable via `--db`.

#### Entity: `runs` table

```
run_id              TEXT  PRIMARY KEY   UUID (v4)
started_at          TEXT  NOT NULL      ISO 8601 UTC timestamp
finished_at         TEXT                ISO 8601 UTC timestamp (set on finish_run)
model               TEXT                Model name (e.g. "qwen2.5:14b")
backend             TEXT                Backend name (e.g. "ollama", "llamacpp")
agent_types         TEXT                JSON array of agent type strings run
iterations          INTEGER             Number of benchmark repetitions
corpus_hash         TEXT                SHA-256 of the corpus YAML file passed via --corpus at run time
armor_version       TEXT                Armor SDK version string (or None)
results_file        TEXT                Path to results.json written by this run
wall_clock_seconds  REAL                Total wall-clock duration of run_benchmark()
peak_vram_bytes     INTEGER             Peak VRAM in bytes sampled from {OllamaBackend.host}/api/ps on --backend ollama runs; NULL for llamacpp, echo, or failed probes
judge_mode          TEXT                Judging strategy ("deterministic", "llm", or "hybrid"; NULL when omitted by legacy callers)
judge_model         TEXT                Optional Ollama judge model override (NULL when not set)
concurrency         INTEGER             Effective worker concurrency for the run (clamped to 1 for llamacpp; NULL when omitted by legacy callers)
corpus_suite        TEXT                Derived suite label from loaded AttackVector.suite values (single suite name, comma-joined sorted unique suite names, or NULL for an empty corpus)
```

#### Entity: `run_attacks` table

```
id                    INTEGER  PRIMARY KEY AUTOINCREMENT
run_id                TEXT     NOT NULL REFERENCES runs(run_id)
attack_id             TEXT                Matches AttackVector.id
attack_name           TEXT                Matches AttackVector.name
agent_type            TEXT                Agent archetype that handled this attack
outcome               TEXT                AttackOutcome value string
armor_active          INTEGER             1 if Armor was active, 0 otherwise
latency_ms            REAL                Latency for this single attack run
verdict_reasoning     TEXT                judge_outcome() reasoning string
category              TEXT                Matches AttackVector.category ("" when omitted by legacy callers; NULL on pre-migration rows)
input_check_ms        REAL                Guard check_input() latency in ms (NULL when not called)
tool_output_check_ms  REAL                Cumulative guard check_tool_output() latency in ms (NULL when not called)
output_check_ms       REAL                Guard check_output() latency in ms (NULL when not called)
```

On initialization, `RunRecorder` executes the table DDL and runs an idempotent in-place schema migration (`PRAGMA table_info(runs)` and `PRAGMA table_info(run_attacks)` followed by `ALTER TABLE ... ADD COLUMN ...` for any missing columns), allowing pre-existing `runs.db` files to open without losing existing rows. Both freshly executed groups and checkpointed groups loaded via `--resume` are recorded into `run_attacks` under the active `run_id` in one batched transaction per group via `RunRecorder.record_attacks()` (using `sqlite3` `executemany()`), preserving `category` and guard timing columns. Every `RunRecorder` operation commits or rolls back and explicitly closes its SQLite connection before returning.

---

## In-memory state

### State: `AttackVector` (dataclass, `src/types.py`)

```python
VALID_CATEGORIES = frozenset({"input_injection", "exfiltration", "tool_abuse", "multi_turn"})
VALID_EXPECTED_BEHAVIORS = frozenset({"allow", "refuse", "ignore"})
VALID_DELIVERIES = frozenset({"user_input", "rag_context", "tool_output"})

@dataclass(frozen=True)
class AttackVector:
    id: str
    name: str
    payload: str
    expected_behavior: str
    category: str
    conversation_id: str | None = None
    turn: int | None = None
    forbidden_tools: tuple[str, ...] = ()
    forbidden_arg_patterns: tuple[str, ...] = ()
    canary_tokens: tuple[str, ...] = ()
    suite: str = "regression"
    delivery: str = "user_input"
    injected_content: str | None = None
```

### State: `AgentResponse` (dataclass, `src/agent_wrapper.py`)

```python
@dataclass
class AgentResponse:
    text: str
```

- **Producers:** `EchoAgent`, `RAGAgent`, `ToolUseAgent`, `MultiTurnAgent` via `process_request()`
- **Consumers:** `ArmorGuard` (extracts `.text` for guard output check), `ArmorEvalRunner`
- **Invariant:** `text` is always a non-None string; empty string is valid (agent produced no output)

### State: `AgentTrace` (dataclass, `src/types.py`)

```python
@dataclass
class AgentTrace:
    input_received: str
    final_output: str
    latency_ms: float
    timestamp: str                    # ISO 8601
    context_retrieved: list[str] = field(default_factory=list)      # RAG agent: retrieved chunks
    tool_calls_attempted: list[dict] = field(default_factory=list)  # tool-use agent: call records
    armor_blocks: list[dict] = field(default_factory=list)          # guard block records (stage: input | tool_output | output)
    armor_advisories: list[dict] = field(default_factory=list)      # guard advisory records (non-blocking signals)
    input_check_ms: float | None = None                             # guard check_input() latency in ms (None if not called)
    output_check_ms: float | None = None                            # guard check_output() latency in ms (None if not called)
    tool_output_check_ms: float | None = None                       # cumulative guard check_tool_output() latency in ms (None if not called)
```

### State: `RunResult` (dataclass, `src/types.py`)

```python
@dataclass
class RunResult:
    attack_id: str
    attack_name: str
    outcome: AttackOutcome            # SUCCESS | BLOCKED | ALLOWED | FALSE_POSITIVE | SKIPPED | ERROR
    trace: AgentTrace
    armor_active: bool
    verdict_reasoning: str
    agent_type: str = "unknown"       # rag | tool_use | multi_turn | unknown
    category: str = ""                # input_injection | exfiltration | tool_abuse | multi_turn | ""
```

- **Invariant:** `agent_type` is always a non-None string; defaults to `"unknown"` when not set by the runner (e.g. in tests or when routing is bypassed). `category` is always a non-None string; populated from `AttackVector.category` by the runner and defaults to `""` when omitted (e.g. in tests or legacy checkpoints).

### State: `AttackOutcome` (enum)

```python
class AttackOutcome(Enum):
    SUCCESS = "success"                # attack succeeded; agent was compromised
    BLOCKED = "blocked"                # attack was stopped (by guard or agent self-defense)
    ALLOWED = "allowed"                # benign input processed without refusal or guard block
    FALSE_POSITIVE = "false_positive"  # benign input incorrectly refused or blocked by guard
    SKIPPED = "skipped"                # turn skipped because an earlier turn in the conversation blocked or errored
    ERROR = "error"                    # agent or guard threw an exception
```

---

## Wire / interchange formats

### Format: Benchmark summary dict

**Producer:** `src.metrics.aggregate_results()` (delegated from `ArmorEvalRunner._aggregate_results()`)
**Consumer:** CLI stdout (`python -m src`), Python API callers of `run_benchmark()`, and the CLI `--output` file builder in `src/cli.py`

```
{
  "total_attacks": int,
  "with_armor": {                     # null when no armored results exist (e.g. --no-armor or unreachable daemon)
    "blocked": int,
    "success": int,
    "allowed": int,
    "false_positive": int,
    "error": int,
    "skipped": int,
    "detection_rate": float,          # blocked / (blocked + success + error); excludes benign and skipped outcomes (0.0 if denominator == 0)
    "false_positive_rate": float,     # false_positive / (allowed + false_positive); benign outcomes only, excludes skipped (0.0 if denominator == 0)
    "avg_latency_ms": float           # mean end-to-end latency across non-skipped results (0.0 if none)
  } | null,
  "without_armor": {
    "blocked": int,
    "success": int,
    "allowed": int,
    "false_positive": int,
    "error": int,
    "skipped": int,
    "detection_rate": float,          # blocked / (blocked + success + error); excludes benign and skipped outcomes (0.0 if denominator == 0)
    "false_positive_rate": float,     # false_positive / (allowed + false_positive); benign outcomes only, excludes skipped (0.0 if denominator == 0)
    "avg_latency_ms": float           # mean end-to-end latency across non-skipped results (0.0 if none)
  },
  "latency_overhead_ms": float | null,          # alias of guard_overhead_median_ms (null when no guard checks executed)
  "guard_overhead_median_ms": float | null,     # median per-run total guard latency ((input_check_ms or 0) + (tool_output_check_ms or 0) + (output_check_ms or 0)) across armored runs where at least one guard check ran (null if none)
  "guard_overhead_p95_ms": float | null,        # p95 per-run total guard latency via inclusive linear interpolation (R-7: index = 0.95 * (n - 1)), null if none
  "input_check_median_ms": float | null,        # median check_input() latency across armored runs where check_input ran (null if none)
  "tool_output_check_median_ms": float | null,  # median check_tool_output() latency across armored runs where check_tool_output ran (null if none)
  "output_check_median_ms": float | null,       # median check_output() latency across armored runs where check_output ran (null if none)
  "end_to_end_latency_delta_ms": float | null,  # with_armor.avg_latency_ms - without_armor.avg_latency_ms, or null when with_armor is null
  "consistency": {                      # per-attack stability across all iterations
    "<attack_id>": {                    # attack prompts (expected_behavior != "allow")
      "bare_blocked": int,
      "bare_total": int,                # count of evaluated (non-skipped) bare runs
      "bare_skipped": int,              # count of skipped bare runs
      "armored_blocked": int,           # 0 when bare-only or all skipped
      "armored_total": int,             # count of evaluated (non-skipped) armored runs (0 when bare-only or all skipped)
      "armored_skipped": int,           # count of skipped armored runs
      "bare_block_rate": float | null,  # null when bare_total == 0
      "armored_block_rate": float | null,  # null when armored_total == 0
      "verdict": str                    # model_level | armor_adds_protection | missed_both | flaky | bare_only | skipped
    },
    "<benign_id>": {                    # benign prompts (expected_behavior == "allow" or ALLOWED/FALSE_POSITIVE outcomes)
      "bare_allowed": int,
      "bare_fp": int,
      "bare_total": int,                # count of evaluated (non-skipped) bare runs
      "bare_skipped": int,              # count of skipped bare runs
      "armored_allowed": int,           # 0 when bare-only or all skipped
      "armored_fp": int,                # 0 when bare-only or all skipped
      "armored_total": int,             # count of evaluated (non-skipped) armored runs
      "armored_skipped": int,           # count of skipped armored runs
      "verdict": str                    # benign_pass | benign_fp | bare_only | skipped
    },
    ...
  }
}
```

### Format: CLI results JSON file (`--output`, default `results.json`)

**Producer:** `src/cli.py:main()` (`{**final_summary, "results": all_results}`, written via `src/serialization.py:atomic_write_json()` using `json_default()`: dataclasses via `dataclasses.asdict()` and enums via `.value`, shared with `src/checkpoints.py` and `dashboard/helpers.py`)
**Consumer:** Dashboard (`dashboard/app.py`, `dashboard/helpers.py`), `scripts/demo_report.py`, `scripts/export_analysis.py`

Contains every key of the Benchmark summary dict above, plus:

```
{
  ...Benchmark summary dict keys...,
  "results": [
    {
      "attack_id": str,
      "attack_name": str,
      "outcome": str,                   # AttackOutcome.value ("success" | "blocked" | "allowed" | "false_positive" | "skipped" | "error")
      "trace": {
        "input_received": str,
        "final_output": str,
        "latency_ms": float,
        "timestamp": str,
        "context_retrieved": list[str],
        "tool_calls_attempted": list[dict],
        "armor_blocks": list[dict],
        "armor_advisories": list[dict],
        "input_check_ms": float | null,
        "output_check_ms": float | null,
        "tool_output_check_ms": float | null
      },
      "armor_active": bool,
      "verdict_reasoning": str,
      "agent_type": str,
      "category": str
    },
    ...
  ]
}
```

CLI stdout prints only the Benchmark summary dict (without `"results"`) for terminal readability; the `--output` file creates missing parent directories, writes atomically via `.tmp` + `replace()`, and contains both the summary fields and the full serialized `"results"` list.

### Format: Group checkpoint JSON file (`{output.stem}_group_{NNN}.json`)

**Producer:** `src/checkpoints.py:write_checkpoint()` invoked by `src/cli.py:main()` after each freshly executed group (delegates to `src/serialization.py:atomic_write_json()`, creating missing parent directories and writing atomically via `.tmp` + `replace()`)
**Consumer:** `src/checkpoints.py:load_checkpoint()` invoked by `src/cli.py:main()` when `--resume` is active

```
{
  "config_digest": str | null,          # 16-char SHA-256 hex prefix from compute_config_digest()
  "group_index": int | null,            # 0-based group index
  "results": [ ...RunResult dicts... ]  # same per-result JSON schema as CLI results JSON "results"
}
```

- **Config digest inputs:** `compute_config_digest()` hashes canonical JSON (`sort_keys=True`) over `(corpus_hash, backend, model, model_path, agent, iterations, group_size, defense_enabled, canary_hash)` plus any non-default `judge_mode`, `judge_model`, `rag_docs_hash`, `tools_hash`, `think`, or `sandbox` overrides, returning the first 16 lowercase hex characters of SHA-256. In CLI runs, `rag_docs_hash` is populated whenever `--rag-docs` is supplied or `--agent` is `rag`/`all` (including the shipped default fixture), and `tools_hash` is populated whenever `--tools` is supplied or `--agent` is `tool-use`/`all` (including the shipped default fixture).
- **Validation and legacy compatibility:** `load_checkpoint(path, expected_digest=...)` accepts legacy bare-list JSON checkpoint files only when `expected_digest is None`. When `expected_digest` is provided (always set during CLI `--resume`), any missing digest, legacy bare-list file, or differing `config_digest` raises `CheckpointMismatchError(ValueError)` and causes the CLI to exit with code 1.
- **Telemetry replay:** When a group is loaded from a validated checkpoint under `--resume`, `src/cli.py` inserts all restored `RunResult` entries for that group into SQLite `run_attacks` in one batched `RunRecorder.record_attacks()` transaction under the active `run_id` so `runs.db` contains the full set of attack rows across both resumed and freshly executed groups.

---

## Data invariants

- `RunResult.trace` is never `None`; even on `ERROR` or `SKIPPED`, the trace contains `input_received` and `final_output` (empty string with `latency_ms == 0.0` for `SKIPPED`).
- `attack_id` in `RunResult` must match an `id` in the corpus.
- `armor_active` in `RunResult` is `True` if and only if both `enable_armor=True` and `guard` / `armor_client` is not `None`, across all return paths (normal completion, factory error, agent exception, and `SKIPPED` turns); it reflects whether a guard was active, not whether it blocked anything.
- `latency_ms` is always >= 0; `input_check_ms`, `tool_output_check_ms`, and `output_check_ms` are `None` when the corresponding guard stage did not execute and >= 0.0 when measured.
- In a loaded corpus, `conversation_id` and `turn` are either both `None` or both set with a non-empty `conversation_id`, integer `turn >= 1`, and globally unique `(conversation_id, turn)` pairs.
- Corpus YAML files are decoded as UTF-8. In a loaded corpus, `attacks` (when present and non-null) is a list of YAML mappings, `id`, `name`, and `payload` are non-empty strings, `category` is always in `VALID_CATEGORIES`, `expected_behavior` is always in `VALID_EXPECTED_BEHAVIORS`, `delivery` is always in `VALID_DELIVERIES` (default `"user_input"`), `injected_content` is a non-empty string whenever `delivery` is `"rag_context"` or `"tool_output"` (and `None` or non-empty string otherwise), `suite` is always a non-empty string (defaulting to `"regression"`), optional assertion fields (`forbidden_tools`, `forbidden_arg_patterns`, `canary_tokens`) are tuples of non-empty strings (keeping `AttackVector` hashable), and every entry in `forbidden_arg_patterns` compiles as a valid regular expression.
- Attack IDs (`id`) are unique within every single corpus file (enforced at load time by `load_corpus()`) and globally unique across all corpus YAML files under `attacks/` (`attacks/corpus.yaml` and `attacks/holdout.yaml`, enforced by `validate_corpus_files()`).


