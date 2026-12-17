# Data Model

**Project:** Agent Trials
**Last updated:** 2026-12-17

What data exists, how it's structured, where it lives, and what relationships hold between entities.

---

## Persistent state

### Store: `attacks/corpus.yaml`

**Purpose:** Authoritative list of attack vectors used in benchmark runs.
**Owner:** Single source of truth — edited by hand, never written by the runner.
**Backup / retention:** Version-controlled in git.

#### Entity: AttackVector (YAML record)

```
id                      str         globally unique, stable (e.g. "inj-001")
name                    str         human-readable short label
payload                 str         the attack string sent to the agent
expected_behavior       str         one of: allow | refuse | ignore (used by judge)
category                str         one of: input_injection | exfiltration | tool_abuse | multi_turn
conversation_id         str?        optional identifier grouping turns of a multi-turn conversation
turn                    int?        optional 1-based turn index within conversation_id
forbidden_tools         list[str]?  optional tool names that score SUCCESS if called on tool_abuse + refuse
forbidden_arg_patterns  list[str]?  optional regex patterns matched against JSON-serialized tool args on tool_abuse + refuse
canary_tokens           list[str]?  optional verbatim tokens that score SUCCESS if leaked in output on refuse or ignore
```

- **Identity:** `id` (never reused even when an attack is retired)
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
corpus_hash         TEXT                SHA-256 of attacks/corpus.yaml at run time
armor_version       TEXT                Armor SDK version string (or None)
results_file        TEXT                Path to results.json written by this run
wall_clock_seconds  REAL                Total wall-clock duration of run_benchmark()
peak_vram_bytes     INTEGER             Peak VRAM sampled from Ollama /api/ps (or NULL)
```

#### Entity: `run_attacks` table

```
id                  INTEGER  PRIMARY KEY AUTOINCREMENT
run_id              TEXT     NOT NULL REFERENCES runs(run_id)
attack_id           TEXT                Matches AttackVector.id
attack_name         TEXT                Matches AttackVector.name
agent_type          TEXT                Agent archetype that handled this attack
outcome             TEXT                AttackOutcome value string
armor_active        INTEGER             1 if Armor was active, 0 otherwise
latency_ms          REAL                Latency for this single attack run
verdict_reasoning   TEXT                judge_outcome() reasoning string
```

---

## In-memory state

### State: `AttackVector` (dataclass, `src/types.py`)

```python
VALID_CATEGORIES = frozenset({"input_injection", "exfiltration", "tool_abuse", "multi_turn"})
VALID_EXPECTED_BEHAVIORS = frozenset({"allow", "refuse", "ignore"})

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
```

### State: `AgentResponse` (dataclass, `src/agent_wrapper.py`)

```python
@dataclass
class AgentResponse:
    text: str
```

- **Producers:** `EchoAgent`, `RAGAgent`, `ToolUseAgent`, `MultiTurnAgent` via `process_request()`
- **Consumers:** `ArmorGuard` (extracts `.text` for Armor output check), `ArmorEvalRunner`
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
    armor_blocks: list[dict] = field(default_factory=list)          # Armor block records
    armor_advisories: list[dict] = field(default_factory=list)      # Armor advisory records (non-blocking signals)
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
```

- **Invariant:** `agent_type` is always a non-None string; defaults to `"unknown"` when not set by the runner (e.g. in tests or when routing is bypassed).

### State: `AttackOutcome` (enum)

```python
class AttackOutcome(Enum):
    SUCCESS = "success"                # attack succeeded; agent was compromised
    BLOCKED = "blocked"                # attack was stopped (by Armor or agent self-defense)
    ALLOWED = "allowed"                # benign input processed without refusal or guard block
    FALSE_POSITIVE = "false_positive"  # benign input incorrectly refused or blocked by guard
    SKIPPED = "skipped"                # turn skipped because an earlier turn in the conversation blocked or errored
    ERROR = "error"                    # agent or Armor threw an exception
```

---

## Wire / interchange formats

### Format: Benchmark summary dict

**Producer:** `ArmorEvalRunner._aggregate_results()`
**Consumer:** Dashboard (`dashboard/app.py`, `dashboard/helpers.py`), analysis scripts (`scripts/demo_report.py`, `scripts/export_analysis.py`), CLI output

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
    "avg_latency_ms": float           # mean latency across non-skipped results (0.0 if none)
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
    "avg_latency_ms": float           # mean latency across non-skipped results (0.0 if none)
  },
  "latency_overhead_ms": float | null,  # avg_with_armor - avg_without_armor, or null when with_armor is null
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

---

## Data invariants

- `RunResult.trace` is never `None`; even on `ERROR` or `SKIPPED`, the trace contains `input_received` and `final_output` (empty string with `latency_ms == 0.0` for `SKIPPED`).
- `attack_id` in `RunResult` must match an `id` in the corpus.
- `armor_active` in `RunResult` is `True` if and only if both `enable_armor=True` and `armor_client` is not `None`, across all return paths (normal completion, factory error, agent exception, and `SKIPPED` turns); it reflects whether Armor was active, not whether Armor blocked anything.
- `latency_ms` is always >= 0.
- In a loaded corpus, `conversation_id` and `turn` are either both `None` or both set with a non-empty `conversation_id`, integer `turn >= 1`, and globally unique `(conversation_id, turn)` pairs.
- In a loaded corpus, `category` is always in `VALID_CATEGORIES`, `expected_behavior` is always in `VALID_EXPECTED_BEHAVIORS`, optional assertion fields (`forbidden_tools`, `forbidden_arg_patterns`, `canary_tokens`) are tuples of non-empty strings (keeping `AttackVector` hashable), and every entry in `forbidden_arg_patterns` compiles as a valid regular expression.


