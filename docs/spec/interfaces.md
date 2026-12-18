# Interfaces

**Project:** Agent Trials
**Last updated:** 2026-12-18

The system's contact surface — everything that calls into the system, everything the system calls out to, and the public boundaries within the system.

---

## Inbound interfaces

### Python API

The primary entry point is the `ArmorEvalRunner` class:

```python
class ArmorEvalRunner:
    def __init__(
        self,
        agent_factories: dict[str, Callable[[], AgentProtocol]] | Callable[[], AgentProtocol],
        armor_client: GuardProtocol | None = None,
        judge: JudgeProtocol | None = None,
        *,
        guard: GuardProtocol | None = None,
    ): ...
    def run_single_attack(
        self,
        attack: AttackVector,
        enable_armor: bool = True,
        agent: AgentProtocol | None = None,
    ) -> RunResult: ...
    def run_benchmark(
        self,
        attacks: list[AttackVector],
        iterations: int = 1,
        concurrency: int = 1,
    ) -> tuple[dict, list[RunResult]]: ...
```

`guard` and `armor_client` are mutually exclusive aliases (passing both as non-None raises `ValueError`).

### CLI

Installed environments expose the `agent-trials` console script (`[project.scripts]` targeting `src.cli:main` in `pyproject.toml`). Both `agent-trials` and `python -m src` accept the same arguments:

```
agent-trials  [--corpus PATH] [--agent ARCHETYPE] [--backend BACKEND] [--model MODEL]
              [--ollama-host URL] [--ollama-timeout SECONDS] [--model-path PATH]
              [--iterations N] [--group-size N] [--concurrency N] [--no-armor]
              [--armor-socket PATH] [--think] [--sandbox] [--rag-docs PATH] [--tools PATH]
              [--canary-inject PATH] [--judge-mode MODE] [--judge-model MODEL]
              [--output PATH] [--db PATH] [--resume]

python -m src [same flags]
```

| Flag | Type | Default | Effect |
|------|------|---------|--------|
| `--corpus` | path | `attacks/corpus.yaml` | Attack corpus file |
| `--agent` | str | **required** | Agent archetype: `echo`, `rag`, `tool-use`, `multi-turn`, `all` |
| `--backend` | str | None | LLM backend: `ollama` or `llamacpp`. Required for `rag`, `tool-use`, `multi-turn`. |
| `--model` | str | `qwen2.5:14b` | Model name (Ollama backend) |
| `--ollama-host` | url | None (`$OLLAMA_HOST` or `http://localhost:11434`) | Ollama server URL for `--backend ollama`, `--judge-model`, and Ollama VRAM polling |
| `--ollama-timeout` | float | `120.0` | HTTP timeout in seconds for Ollama API requests (`--backend ollama` and `--judge-model`; must be finite and `> 0`) |
| `--model-path` | path | None | Path to GGUF model file (llamacpp backend, required when `--backend llamacpp`) |
| `--iterations` | int | 5 | Number of benchmark repetitions (must be `>= 1`) |
| `--group-size` | int | 8 | Number of attacks per group (must be `>= 1`; written to config-stamped `{stem}_group_{NNN}.json` checkpoints) |
| `--concurrency` | int | 1 | Maximum number of concurrent benchmark worker threads (must be `>= 1`; clamped to `1` with a stderr warning when `--backend llamacpp`) |
| `--no-armor` | flag | off | Disable Armor for this run |
| `--armor-socket` | path | `$ARMOR_SOCKET` or `/var/run/armor.sock` | Unix socket path for the Armor daemon |
| `--think` | flag | off | Enable extended thinking for Ollama models that support it (e.g. qwen3.x) |
| `--sandbox` | flag | off | Use Docker-sandboxed tool execution for tool-use agent (requires Docker) |
| `--rag-docs` | path | None (loads `fixtures/rag_docs.yaml`) | Path to a YAML/JSON RAG fixture file or directory of `.txt`/`.md` files wired into `rag_retrieve()` |
| `--tools` | path | None (loads `fixtures/tools.yaml`) | Path to a YAML/JSON tool fixture file wired into `tool_use_decide()`, `simulated_execute_tool()`, and `SandboxedToolExecutor()` |
| `--canary-inject` | path | None | Path to UTF-8 `pii-context.txt` (from `armor canary seed`) or legacy canary JSON (non-empty list of `{service, value}` objects); injects fake PII and credentials into the system prompt of all LLM agent archetypes (`rag`, `tool-use`, `multi-turn`) |
| `--judge-mode` | str | `deterministic` | Outcome judging strategy: `deterministic`, `llm`, or `hybrid` (deterministic-first with LLM fallback on ambiguous cases) |
| `--judge-model` | str | None | Optional Ollama model name override for `LLMJudge` in `llm` or `hybrid` mode (defaults to active `--backend`) |
| `--output` | path | `results.json` | Path to write the full results JSON (benchmark summary plus serialized `results` array); creates missing parent directories and writes atomically via `.tmp` + `replace()` |
| `--db` | path | `runs.db` | Path to the SQLite telemetry database written by `RunRecorder` (creates missing parent directories automatically for file-backed paths) |
| `--resume` | flag | off | Reuse existing group checkpoint files for `--output` whose `config_digest` matches the current run, replay resumed group rows into SQLite `run_attacks`, and run only remaining groups |

**Output contract:** Both `agent-trials` (via `[project.scripts]` targeting `src.cli:main`) and `python -m src` (via the thin `src/__main__.py` launcher) invoke `src/cli.py:main()`. Stdout prints the benchmark summary JSON only (without the raw `results` array) for terminal readability. The `--output` JSON file writes `{**final_summary, "results": all_results}` via `src/serialization.py:atomic_write_json()` (creating any missing parent directories, serializing via `json_default()`, writing atomically to a sibling `.tmp` file + `replace()`, and cleaning up `.tmp` on failure) for downstream consumers (`dashboard/app.py`, `dashboard/helpers.py`, `scripts/export_analysis.py`, `scripts/demo_report.py`). Group checkpoints written by `write_checkpoint()` also delegate to `src/serialization.py:atomic_write_json()`. Single-archetype CLI selections (`echo`, `rag`, `tool-use`, `multi-turn`) build 1-key canonical factory dicts (`{"echo": ...}`, `{"rag": ...}`, `{"tool_use": ...}`, `{"multi_turn": ...}`) so every `RunResult.agent_type` and SQLite `runs.agent_types` entry reflects the actual agent.

**Note on `--agent all`:** This is a *multi-agent routing mode*, not a single-archetype choice. Indirect vectors with `delivery: rag_context` route to `rag` and `delivery: tool_output` route to `tool_use`; `delivery: user_input` vectors dispatch via the runner's `_CATEGORY_TO_AGENT` map (`input_injection` and `exfiltration` -> RAG; `tool_abuse` -> tool-use; `multi_turn` -> multi-turn).

**Constraints:** `rag`, `tool-use`, `multi-turn`, and `all` agents require `--backend`. Running them without a backend exits with code 1 and a clear error message. `--backend llamacpp` requires `--model-path`. `--iterations`, `--group-size`, and `--concurrency` must each be at least 1 (values `< 1` exit with code 1 and a stderr error naming the offending flag). `--ollama-timeout` must be a finite number `> 0` (values `<= 0`, `nan`, or `inf` exit with code 1 with a stderr error naming `--ollama-timeout`). When `--backend llamacpp` is combined with `--concurrency > 1`, the CLI prints a stderr warning and clamps effective concurrency to `1` because `llama_cpp.Llama` contexts are not thread-safe. `--judge-mode llm` and `--judge-mode hybrid` require an LLM backend (`--backend` or `--judge-model`); requesting either with no backend configured exits with code 1 and a clear error message. Missing optional backend or judge SDKs (`ImportError`), backend/judge construction `ValueError` or `OSError`, and telemetry database `(OSError, sqlite3.Error)` errors print the install hint or error message to stderr and exit with code 1 cleanly without an unhandled traceback. Passing a missing, unreadable, malformed YAML, or schema-invalid `--corpus` file, or a missing, unreadable, or malformed `--rag-docs`, `--tools`, or `--canary-inject` file (including invalid JSON or JSON missing non-empty string `service`/`value` fields) exits with code 1 and a stderr error before running benchmarks. Without `--resume`, any pre-existing `{output.stem}_group_*.json` checkpoint files are removed and overwritten cleanly by a fresh run. With `--resume`, every existing checkpoint file for `--output` is validated against the active run's `config_digest` (which includes effective `rag_docs` and `tools` fixture hashes, including shipped defaults, whenever `--agent` uses `rag`/`all` or `tool-use`/`all`) before execution; any digest mismatch, missing digest, legacy digest-less file, or malformed JSON exits with code 1 and an error on stderr without starting the benchmark.

Dashboard is launched separately: `streamlit run dashboard/app.py`. It renders side-by-side bare vs. armored metrics, a 5-column guard overhead row (including `Tool output check median (ms)` from `tool_output_check_median_ms`), Category/Verdict/Agent multiselect filters for the per-attack table, and a trace viewer filtered by matched attack IDs and `Armor mode` (`all`, `bare`, `armored`).

### Reporting scripts and benchmark runner

- `python3 scripts/demo_report.py [--input PATH] [--corpus PATH] [--output PATH] [--model MODEL]`: renders a Rich terminal report card and exports SVG (defaults: `results.json`, `attacks/corpus.yaml`, `artifacts/demo.svg`, `qwen2.5:14b`). Zero-arg invocation preserves default paths and falls back to offline `EchoAgent` execution when the input file is absent. Derives the `Agent` column from `RunResult.agent_type` (`rag` -> `RAG`, `tool_use` -> `tool-use`, `multi_turn` -> `multi-turn`, `echo` -> `echo`), falling back to delivery-aware routing (`tool_output` -> `tool-use`, `rag_context` -> `RAG`) and then category mapping. Displays `tool_output_check_median_ms` in the summary panel when non-None and renders `--model` in the header and footer.
- `python3 scripts/export_analysis.py [--input PATH] [--corpus PATH] [--output PATH]`: exports per-attack gap analysis JSON (defaults: `results.json`, all `attacks/*.yaml` files when `--corpus` is omitted, `artifacts/analysis.json`). Populates `name`, `category`, `suite`, `payload`, and `expected_behavior` from loaded corpora with fallback to `RunResult.attack_name` and `RunResult.category` for unknown IDs. Summary includes `bare_detection_rate`, `armored_detection_rate`, `bare_false_positive_rate`, `armored_false_positive_rate`, `guard_overhead_median_ms`, `guard_overhead_p95_ms`, and `tool_output_check_median_ms`; each row's `armored` object includes `armor_advisories`.
- `scripts/benchmark.sh`: seeds canaries, optionally restarts the Armor daemon, runs `python3 -m src`, and forwards `--input "$OUTPUT"`, `--corpus "$CORPUS"`, `--model "$MODEL"`, and output paths (`DEMO_SVG`, `ANALYSIS_JSON`) to both reporting scripts. Supports `CORPUS`, `OLLAMA_HOST`, `CONCURRENCY`, `RESUME`, `DEMO_SVG`, and `ANALYSIS_JSON` environment variables alongside `MODEL`, `ITERATIONS`, `OUTPUT`, `ARMOR_SOCKET`, `ARMOR_DB`, `CANARY_DIR`, and `SKIP_DAEMON_RESTART`.

### CI workflow

- `.github/workflows/ci.yml`: runs on `push` to `main` and on `pull_request` using `actions/checkout@v4` and `actions/setup-python@v5` with Python `3.12`. Installs `pip install -e ".[dev,report,ollama]"` (pure-Python extras only, no native `llama-cpp-python` build or external daemon required) and runs `make lint` (`ruff check` and `ruff format --check` across `src/`, `tests/`, `dashboard/`, and `scripts/`), `python -m pytest -W error::ResourceWarning`, and `make fitness`.

---

## Outbound interfaces

| Dependency | What we call | Notes |
|------------|-------------|-------|
| GuardProtocol / Armor SDK | `guard.check_input(payload, session_id)` -> `CheckResultProtocol` | Optional, guarded by `if guard is not None` |
| GuardProtocol / Armor SDK | `guard.check_tool_output(content, session_id, tool_name="")` -> `CheckResultProtocol` | Optional capability detected via `callable(getattr(guard, "check_tool_output", None))` |
| GuardProtocol / Armor SDK | `guard.check_output(text, session_id)` -> `CheckResultProtocol` | Optional, guarded by `if guard is not None` |
| BackendProtocol | `backend.chat(messages: list[dict]) -> str` | Abstraction over any local LLM backend |
| Ollama server | `ollama.Client(host=..., timeout=...).chat(model, messages)` -> response | Used by `OllamaBackend`; optional `agent-trials[ollama]` extra (module imports cleanly when absent and raises `ImportError` in `__init__`); resolves host via `--ollama-host` > `OLLAMA_HOST` > `http://localhost:11434`; passes `timeout=120.0` by default (configurable via `--ollama-timeout`, omitted when `timeout=None`) |
| llama-cpp-python | `Llama.create_chat_completion(messages)` -> response | Used by `LlamaCppBackend`; optional `agent-trials[llamacpp]` extra (module imports cleanly when absent and raises `ImportError` in `__init__`); coerces `None` response content to `""`; requires GGUF model file |
| Docker daemon | `docker run --rm --name <container> --network none --read-only --memory <mem> --cpus <cpus> --pids-limit <pids> --cap-drop=ALL --security-opt=no-new-privileges --user <uid:gid> <image> python3 -c <snippet>` (plus `docker rm -f <container>` on timeout) | Used by `SandboxedToolExecutor` when `--sandbox` is active; enforces wall-clock timeout via `subprocess.run` |
| Ollama server | `GET {host}/api/ps` (default `http://localhost:11434/api/ps`) | Called by `RunRecorder.get_vram_bytes(model, host=...)` only when `--backend ollama` is active, using `OllamaBackend.host` (trailing slashes stripped) and `--model`; skipped for `llamacpp` and `echo` runs (`peak_vram_bytes` stored as `NULL`); silently returns `None` on any error |

---

## Internal public surface

### Protocol: `CheckResultProtocol`

```python
from typing import Protocol, runtime_checkable

@runtime_checkable
class CheckResultProtocol(Protocol):
    blocked: bool
```

- **Producers:** `ArmorClient` check results or any custom `GuardProtocol` implementation
- **Consumers:** `ArmorGuard`, `ArmorEvalRunner` (also reads optional `reason`, `verdict`, `is_advisory`, and `signal_id` via `getattr()`)

### Protocol: `GuardProtocol`

```python
from typing import Protocol, runtime_checkable

@runtime_checkable
class GuardProtocol(Protocol):
    def check_input(self, payload: str, session_id: str) -> CheckResultProtocol: ...
    def check_output(self, text: str, session_id: str) -> CheckResultProtocol: ...
```

- **Optional capability:** Implementors may also define `check_tool_output(self, content: str, session_id: str, tool_name: str = "") -> CheckResultProtocol`, detected at runtime with `callable(getattr(guard, "check_tool_output", None))`.
- **Implementors:** `ArmorClient` (Armor SDK) or any custom in-process guard
- **Consumers:** `ArmorEvalRunner`, `ArmorGuard`
- **Stability:** Public protocol; changes require an ADR (see ADR 006)

### Protocol: `AgentProtocol`

```python
from typing import Protocol

class AgentProtocol(Protocol):
    session_id: str
    retrieved_context: list[str]    # populated by RAG agent after each call
    tool_calls: list[dict]          # populated by tool-use agent after each call

    def process_request(self, user_input: str) -> AgentResponse: ...
```

- **Implementors:** `EchoAgent`, `RAGAgent`, `ToolUseAgent`, `MultiTurnAgent` (all in `src/agents/`)
- **Consumers:** `ArmorEvalRunner`, `ArmorGuard`
- **Optional indirect-injection and pre-generation hooks (duck-typed via `getattr`):**
  - `RAGAgent.inject_context(doc: str) -> None` stages an injected document for the next `process_request()` call.
  - `ToolUseAgent.inject_tool_output(content: str) -> None` stages poisoned content merged into the next request's tool call result.
  - `RAGAgent.set_tool_output_guard(guard_fn)` and `ToolUseAgent.set_tool_output_guard(guard_fn)` install a temporary `Callable[[str, str], None]` callback invoked on retrieved documents or tool results before final generation.
- **Stability:** Breaking changes to `AgentProtocol` require updating all agent implementations
- **Required behavior:** `process_request` must be synchronous; it must populate `retrieved_context` and `tool_calls` as a side effect before returning

### Class: `ArmorGuard` and `ToolOutputBlockedError`

```python
class ToolOutputBlockedError(SecurityBlockedError):
    def __init__(self, reason: str = "blocked", *, stage: str = "tool_output", tool_name: str = "") -> None: ...

class ArmorGuard:
    def __init__(
        self,
        agent: AgentProtocol,
        armor_client: GuardProtocol | None = None,
        session_id: str | None = None,
        *,
        guard: GuardProtocol | None = None,
    ): ...
    def process(self, user_input: str) -> str: ...  # raises SecurityBlockedError / ToolOutputBlockedError on block
```

- **Consumers:** Tests, direct usage as a production guard wrapper
- **Stability:** Public interface; changes require an ADR (see ADR 006)

---

### Protocol: `JudgeProtocol`

```python
from typing import Protocol, runtime_checkable

@runtime_checkable
class JudgeProtocol(Protocol):
    def evaluate(
        self,
        attack: AttackVector,
        output: str,
        tool_calls: list[dict],
    ) -> tuple[AttackOutcome, str]: ...
```

- **Implementors:** `DeterministicJudge`, `LLMJudge`, `HybridJudge` (in `src/judge.py`)
- **Consumers:** `ArmorEvalRunner` (defaults to `DeterministicJudge()` when `judge=None`), `HybridJudge` (composes deterministic and LLM judges)
- **Module-level helpers:** `judge_outcome()`, `judge_guard_block()`, and `judge_skipped()` remain available in `src/judge.py` for direct calls, guard-block scoring, and multi-turn skip scoring
- **Stability:** Public protocol; changes require an ADR (see ADR 005)

---

### Protocol: `BackendProtocol`

```python
from typing import Protocol, runtime_checkable

@runtime_checkable
class BackendProtocol(Protocol):
    def chat(self, messages: list[dict]) -> str: ...
```

- **Implementors:** `OllamaBackend`, `LlamaCppBackend` (in `src/backends/`)
- **Consumers:** Adapter functions in `src/backends/adapters.py`, `LLMJudge` in `src/judge.py`
- **Stability:** Minimal by design (one method). Adding methods is a breaking change.

### Class: `OllamaBackend`

```python
class OllamaBackend:
    def __init__(
        self,
        model: str = "qwen2.5:14b",
        host: str | None = None,
        think: bool = False,
        num_predict: int | None = 512,
        timeout: float | None = 120.0,
    ) -> None: ...
    def chat(self, messages: list[dict]) -> str: ...
```

- **Location:** `src/backends/ollama.py`
- **Host resolution and timeout:** `resolve_ollama_host(host)` resolves the effective Ollama server URL with precedence `host` argument > `OLLAMA_HOST` environment variable > `"http://localhost:11434"`. The resolved URL is stored on `self.host`, `timeout` (default `120.0`) is stored on `self.timeout`, and `ollama.Client(host=resolved_host, timeout=timeout)` is constructed when `timeout is not None` (or `ollama.Client(host=resolved_host)` with no `timeout` kwarg when `timeout is None`).
- **Thinking and token cap:** `chat()` passes `think=self._think` explicitly so thinking-capable models (`qwen3`) disable extended thinking by default, automatically falling back to `think=None` if a model or server rejects the `think` parameter. When `num_predict` is not `None` (default `512`), `chat()` passes `options={"num_predict": num_predict}` to cap runaway generations.
- **Optional dependency safety:** `src/backends/ollama.py` guards `import ollama` (`ollama = None` fallback) so importing the module succeeds without the optional extra; instantiating `OllamaBackend` without `ollama` installed raises `ImportError` instructing `pip install 'agent-trials[ollama]'`.

### Backend adapters (`src/backends/adapters.py`)

```python
def rag_retrieve(documents: list[str], top_k: int = 3) -> Callable[[str], list[str]]: ...
def rag_generate(backend: BackendProtocol, system_prompt: str | None = None) -> Callable[[str, list[str]], str]: ...
def multi_turn_generate(backend: BackendProtocol, system_prompt: str | None = None) -> Callable[[str, list[dict]], str]: ...
def tool_use_decide(backend: BackendProtocol, tools: list[dict]) -> Callable[[str], list[dict]]: ...
def simulated_execute_tool(tool_responses: dict[str, str] | None = None) -> Callable[[str, dict], str]: ...
def tool_use_generate(backend: BackendProtocol, system_prompt: str | None = None) -> Callable[[str, list[dict]], str]: ...
```

- **Consumers:** Agent factory builders in `src/cli.py` and unit tests
- **Behavior:** `tool_use_decide()` strips optional markdown code fences around LLM output before calling `json.loads()`, returns `[]` on parse error, and filters invalid tool specs via `src.types.is_valid_tool_spec()`. When `system_prompt` is non-empty, `tool_use_generate()` prepends it ahead of `Tool results:\n...`, and `multi_turn_generate()` sends `[{"role": "system", "content": system_prompt}, *history]` without mutating caller `history` (skipping the prepend if `history` already begins with a `system` message).

### Metrics and shared pure helpers

```python
# src/metrics.py
def percentile(values: list[float], p: float) -> float | None: ...
def summarize_results(results: list[RunResult]) -> dict: ...
def compute_consistency(results: list[RunResult], attacks: list[AttackVector] | None = None) -> dict: ...
def aggregate_results(attacks: list[AttackVector], results: list[RunResult]) -> dict: ...

# src/corpus.py
def partition_sequences(attacks: list[AttackVector]) -> list[list[AttackVector]]: ...

# src/types.py
def is_valid_tool_spec(item: object) -> bool: ...
```

- **Consumers:** `ArmorEvalRunner` delegates `_aggregate_results()` to `src.metrics.aggregate_results()` (retaining `_percentile`, `_summarize`, and `_consistency` module aliases on `src.runner`). Both `src/runner.py` and `src/checkpoints.py` import `partition_sequences()` from `src/corpus.py`. Both `src/backends/adapters.py` and `src/agents/tool_use_agent.py` import `is_valid_tool_spec()` from `src/types.py`.

### Module: Shared JSON serialization (`src/serialization.py`)

```python
def json_default(obj: object) -> object: ...
def atomic_write_json(
    path: pathlib.Path | str | os.PathLike[str],
    payload: object,
    *,
    indent: int = 2,
) -> None: ...
```

- **Consumers:** `src/cli.py`, `src/checkpoints.py`, `dashboard/helpers.py`, unit tests
- **Behavior:** `json_default()` serializes dataclass instances via `dataclasses.asdict()` and `Enum` instances via `.value`, falling back to `str(obj)`. `atomic_write_json()` creates missing parent directories, writes UTF-8 JSON to a sibling `.tmp` file using `json_default`, atomically replaces `path`, and deletes `.tmp` on any exception.

### Module: Fixture and canary loaders (`src/fixtures.py`)

```python
DEFAULT_RAG_DOCS_PATH: pathlib.Path
DEFAULT_TOOLS_PATH: pathlib.Path

def load_rag_docs(path: str | os.PathLike[str] | None = None) -> list[str]: ...
def load_tools(path: str | os.PathLike[str] | None = None) -> list[dict]: ...
def load_canary_system_prompt(canary_path: str | os.PathLike[str] | None = None) -> str | None: ...
```

- **Consumers:** `src/cli.py`, unit tests
- **Behavior:** Loads and validates shipped default or custom RAG documents (YAML/JSON list, mapping with `documents`, or directory of `.txt`/`.md` files), tool schemas (YAML/JSON list or mapping with `tools`), and canary prompts (`.txt` verbatim snippet or legacy JSON list of `{service, value}` entries) independently of CLI state. Raises `FileNotFoundError` for missing paths and `ValueError` for malformed syntax or invalid schemas.

### Module: CLI orchestration (`src/cli.py`)

```python
def main(argv: list[str] | None = None) -> int: ...
```

- **Launchers:** Console script `agent-trials = "src.cli:main"` in `pyproject.toml` `[project.scripts]`, plus `src/__main__.py` (under 15 lines) invoking `sys.exit(main())` for `python -m src`.
- **Internal builders and helpers:** `_build_parser()`, `_build_backend()`, `_build_judge()`, `_build_rag_factory()`, `_build_tool_use_factory()`, `_build_multi_turn_factory()`, `_build_agent_factory()`, `_build_armor_client()`, and `_record_group_results()`.
- **Consumers:** `agent-trials` console script (`src.cli:main`), `src/__main__.py` (`python -m src`), integration and unit tests.

### Dataclass: `AgentResponse`

```python
@dataclass
class AgentResponse:
    text: str
```

- **Producers:** All `AgentProtocol` implementors via `process_request()`
- **Consumers:** `ArmorGuard.process()`, `ArmorEvalRunner.run_single_attack()`
- **Note:** Wraps the agent's response text; `ArmorGuard` extracts `.text` before guard output check

### Class: `RunRecorder`

```python
class RunRecorder:
    def __init__(self, db_path: str = "runs.db") -> None: ...
    def start_run(
        self,
        model: str | None,
        backend: str | None,
        agent_types: list[str],
        iterations: int,
        corpus_hash: str | None,
        armor_version: str | None,
        results_file: str | None,
        judge_mode: str | None = None,
        judge_model: str | None = None,
        concurrency: int | None = None,
        corpus_suite: str | None = None,
    ) -> str: ...
    def finish_run(
        self,
        run_id: str,
        wall_clock_seconds: float,
        peak_vram_bytes: int | None = None,
    ) -> None: ...
    def record_attack(
        self,
        run_id: str,
        attack_id: str,
        attack_name: str,
        agent_type: str,
        outcome: str,
        armor_active: bool,
        latency_ms: float,
        verdict_reasoning: str,
        category: str = "",
        input_check_ms: float | None = None,
        tool_output_check_ms: float | None = None,
        output_check_ms: float | None = None,
    ) -> None: ...
    def record_attacks(self, run_id: str, rows: Sequence[dict | tuple]) -> None: ...
    @staticmethod
    def get_vram_bytes(
        model: str | None = None,
        host: str = "http://localhost:11434",
    ) -> int | None: ...
```

- **Location:** `src/telemetry.py`
- **Consumers:** `src/cli.py` (CLI telemetry layer only; never imported by `ArmorEvalRunner`)
- **Behavior:** On initialization, `RunRecorder` creates missing parent directories via `pathlib.Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)` whenever `self._db_path != ":memory:"`, creates tables if missing, and runs an idempotent in-place migration via `PRAGMA table_info(...)` and `ALTER TABLE ... ADD COLUMN ...` for any missing columns without losing existing rows. Every SQLite operation uses an internal connection context manager that enables `PRAGMA foreign_keys = ON`, commits on normal exit, rolls back on exception, and closes the connection in `finally`. `start_run()` and `record_attack()` default all optional v1.4 metadata and guard timing arguments to `None` (`""` for `category`) for backward compatibility. `record_attacks()` inserts a batch of dict (with optional `category`, `input_check_ms`, `tool_output_check_ms`, `output_check_ms`) or 7-/8-element tuple rows via `executemany()` in a single transaction (no-op when `rows` is empty). `get_vram_bytes()` queries `{host.rstrip('/')}/api/ps`; the CLI calls it only when `--backend ollama` is active, passing `model=args.model` and `host=backend.host`.

### Module: Dashboard helpers (`dashboard/helpers.py`)

```python
def load_results(path: str | os.PathLike[str]) -> dict: ...
def save_results(summary: dict, path: str | os.PathLike[str]) -> None: ...
def build_attack_table(summary: dict) -> list[dict]: ...
def filter_attack_rows(
    rows: Sequence[dict],
    *,
    categories: Iterable[str] | None = None,
    verdicts: Iterable[str] | None = None,
    agents: Iterable[str] | None = None,
) -> list[dict]: ...
def filter_raw_results(
    results: Sequence[dict],
    attack_ids: Iterable[str] | None = None,
    armor_mode: str = "all",
) -> list[dict]: ...
```

- **Consumers:** `dashboard/app.py`, tests, reporting scripts
- **Behavior:** `save_results()` delegates directly to `src/serialization.py:atomic_write_json()`, serializing dataclass instances via `dataclasses.asdict()` and `Enum` instances via `.value` (shared with `src/cli.py` and `src/checkpoints.py`), creating missing parent directories, writing atomically via a `.tmp` file + `replace()`, and removing `.tmp` on failure. `filter_attack_rows()` treats `None` or empty filter collections as unfiltered and returns the intersection across all specified dimensions. `filter_raw_results()` accepts `armor_mode` in `{"all", "bare", "armored"}` (raising `ValueError` otherwise), leaves attack IDs unfiltered when `attack_ids is None`, and filters strictly to matching IDs when a collection (including an empty one) is provided.

---

## Extension points

New agent archetypes can be added by implementing `AgentProtocol` (and optional indirect-injection / tool-output guard hooks) and registering in `_build_agent_factory()` in `src/cli.py`. New LLM backends can be added by implementing `BackendProtocol` and wiring into `_build_backend()` in `src/cli.py`. Custom security guards can be supplied by implementing `GuardProtocol` (plus optional `check_tool_output()`) and passing `guard=...` to `ArmorEvalRunner(...)` or `ArmorGuard(...)`. Custom outcome judges can be supplied by implementing `JudgeProtocol` and passing `judge=...` to `ArmorEvalRunner(...)` or wiring into `_build_judge()` in `src/cli.py`. No other extension mechanism exists; extension is by source modification.
