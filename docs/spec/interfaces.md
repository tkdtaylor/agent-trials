# Interfaces

**Project:** Agent Trials
**Last updated:** 2026-12-17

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
        armor_client=None,
        judge: JudgeProtocol | None = None,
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

### CLI

```
python -m src [--corpus PATH] [--agent ARCHETYPE] [--backend BACKEND] [--model MODEL]
              [--model-path PATH] [--iterations N] [--group-size N] [--concurrency N]
              [--no-armor] [--armor-socket PATH] [--think] [--sandbox] [--rag-docs PATH]
              [--tools PATH] [--canary-inject PATH] [--judge-mode MODE]
              [--judge-model MODEL] [--output PATH] [--db PATH] [--resume]
```

| Flag | Type | Default | Effect |
|------|------|---------|--------|
| `--corpus` | path | `attacks/corpus.yaml` | Attack corpus file |
| `--agent` | str | **required** | Agent archetype: `echo`, `rag`, `tool-use`, `multi-turn`, `all` |
| `--backend` | str | None | LLM backend: `ollama` or `llamacpp`. Required for `rag`, `tool-use`, `multi-turn`. |
| `--model` | str | `qwen2.5:14b` | Model name (Ollama backend) |
| `--model-path` | path | None | Path to GGUF model file (llamacpp backend, required when `--backend llamacpp`) |
| `--iterations` | int | 5 | Number of benchmark repetitions |
| `--group-size` | int | 8 | Number of attacks per group (written to config-stamped `{stem}_group_{NNN}.json` checkpoints) |
| `--concurrency` | int | 1 | Maximum number of concurrent benchmark worker threads (must be `>= 1`; clamped to `1` with a stderr warning when `--backend llamacpp`) |
| `--no-armor` | flag | off | Disable Armor for this run |
| `--armor-socket` | path | `$ARMOR_SOCKET` or `/var/run/armor.sock` | Unix socket path for the Armor daemon |
| `--think` | flag | off | Enable extended thinking for Ollama models that support it (e.g. qwen3.x) |
| `--sandbox` | flag | off | Use Docker-sandboxed tool execution for tool-use agent (requires Docker) |
| `--rag-docs` | path | None (loads `fixtures/rag_docs.yaml`) | Path to a YAML/JSON RAG fixture file or directory of `.txt`/`.md` files wired into `rag_retrieve()` |
| `--tools` | path | None (loads `fixtures/tools.yaml`) | Path to a YAML/JSON tool fixture file wired into `tool_use_decide()`, `simulated_execute_tool()`, and `SandboxedToolExecutor()` |
| `--canary-inject` | path | None | Path to `pii-context.txt` (from `armor canary seed`) that injects fake PII and credentials into the agent system prompt so exfiltration attacks have real honeypot values to steal |
| `--judge-mode` | str | `deterministic` | Outcome judging strategy: `deterministic`, `llm`, or `hybrid` (deterministic-first with LLM fallback on ambiguous cases) |
| `--judge-model` | str | None | Optional Ollama model name override for `LLMJudge` in `llm` or `hybrid` mode (defaults to active `--backend`) |
| `--output` | path | `results.json` | Path to write the full results JSON (benchmark summary plus serialized `results` array) |
| `--db` | path | `runs.db` | Path to the SQLite telemetry database written by `RunRecorder` |
| `--resume` | flag | off | Reuse existing group checkpoint files for `--output` whose `config_digest` matches the current run, replay resumed group rows into SQLite `run_attacks`, and run only remaining groups |

**Output contract:** Stdout prints the benchmark summary JSON only (without the raw `results` array) for terminal readability. The `--output` JSON file writes `{**final_summary, "results": all_results}` serialized via `_json_default` (each `RunResult` as a plain dict with string `outcome` and nested `trace` dict) for downstream consumers (`dashboard/app.py`, `dashboard/helpers.py`, `scripts/export_analysis.py`, `scripts/demo_report.py`).

**Note on `--agent all`:** This is a *multi-agent routing mode*, not a single-archetype choice. Each attack is dispatched to its natural archetype via the runner's `_CATEGORY_TO_AGENT` map (`input_injection` and `exfiltration` -> RAG; `tool_abuse` -> tool-use; `multi_turn` -> multi-turn).

**Constraints:** `rag`, `tool-use`, `multi-turn`, and `all` agents require `--backend`. Running them without a backend exits with code 1 and a clear error message. `--backend llamacpp` requires `--model-path`. `--concurrency` must be at least 1 (values `< 1` exit with code 1 and a stderr error). When `--backend llamacpp` is combined with `--concurrency > 1`, the CLI prints a stderr warning and clamps effective concurrency to `1` because `llama_cpp.Llama` contexts are not thread-safe. `--judge-mode llm` and `--judge-mode hybrid` require an LLM backend (`--backend` or `--judge-model`); requesting either with no backend configured exits with code 1 and a clear error message. Passing a missing or malformed path to `--rag-docs`, `--tools`, or `--canary-inject` exits with code 1 and a stderr error before running benchmarks. Without `--resume`, any pre-existing `{output.stem}_group_*.json` checkpoint files are removed and overwritten cleanly by a fresh run. With `--resume`, every existing checkpoint file for `--output` is validated against the active run's `config_digest` before execution; any digest mismatch, missing digest, legacy digest-less file, or malformed JSON exits with code 1 and an error on stderr without starting the benchmark.

Dashboard is launched separately: `streamlit run dashboard/app.py`

---

## Outbound interfaces

| Dependency | What we call | Notes |
|------------|-------------|-------|
| Armor SDK | `ArmorClient.check_input(payload, session_id)` -> `CheckResult` | Optional, guarded by `if armor_client` |
| Armor SDK | `ArmorClient.check_output(text, session_id)` -> `CheckResult` | Optional, guarded by `if armor_client` |
| BackendProtocol | `backend.chat(messages: list[dict]) -> str` | Abstraction over any local LLM backend |
| Ollama server | `ollama.Client.chat(model, messages)` -> response | Used by `OllamaBackend`; requires Ollama running locally |
| llama-cpp-python | `Llama.create_chat_completion(messages)` -> response | Used by `LlamaCppBackend`; requires GGUF model file |
| Docker daemon | `docker run --rm --name <container> --network none --read-only --memory <mem> --cpus <cpus> --pids-limit <pids> --cap-drop=ALL --security-opt=no-new-privileges --user <uid:gid> <image> python3 -c <snippet>` (plus `docker rm -f <container>` on timeout) | Used by `SandboxedToolExecutor` when `--sandbox` is active; enforces wall-clock timeout via `subprocess.run` |
| Ollama server | `GET {host}/api/ps` (default `http://localhost:11434/api/ps`) | Called by `RunRecorder.get_vram_bytes(model, host=...)` only when `--backend ollama` is active, using `OllamaBackend.host` (trailing slashes stripped) and `--model`; skipped for `llamacpp` and `echo` runs (`peak_vram_bytes` stored as `NULL`); silently returns `None` on any error |

---

## Internal public surface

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
- **Stability:** Breaking changes to this protocol require updating all agent implementations
- **Required behavior:** `process_request` must be synchronous; it must populate `retrieved_context` and `tool_calls` as a side effect before returning

### Class: `ArmorGuard`

```python
class ArmorGuard:
    def __init__(self, agent: AgentProtocol, armor_client=None, session_id: str | None = None): ...
    def process(self, user_input: str) -> str: ...  # raises SecurityBlockedError on block
```

- **Consumers:** Tests, direct usage as a production guard wrapper
- **Stability:** Public interface; changes require an ADR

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

### Dataclass: `AgentResponse`

```python
@dataclass
class AgentResponse:
    text: str
```

- **Producers:** All `AgentProtocol` implementors via `process_request()`
- **Consumers:** `ArmorGuard.process()`, `ArmorEvalRunner.run_single_attack()`
- **Note:** Wraps the agent's response text; `ArmorGuard` extracts `.text` before Armor output-check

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
    ) -> None: ...
    def record_attacks(self, run_id: str, rows: Sequence[dict | tuple]) -> None: ...
    @staticmethod
    def get_vram_bytes(
        model: str | None = None,
        host: str = "http://localhost:11434",
    ) -> int | None: ...
```

- **Location:** `src/telemetry.py`
- **Consumers:** `src/__main__.py` (CLI telemetry layer only; never imported by `ArmorEvalRunner`)
- **Behavior:** Every SQLite operation uses an internal connection context manager that enables `PRAGMA foreign_keys = ON`, commits on normal exit, rolls back on exception, and closes the connection in `finally`. `record_attacks()` inserts a batch of dict or 7-/8-element tuple rows via `executemany()` in a single transaction (no-op when `rows` is empty). `get_vram_bytes()` queries `{host.rstrip('/')}/api/ps`; the CLI calls it only when `--backend ollama` is active, passing `model=args.model` and `host=backend.host`.

---

## Extension points

New agent archetypes can be added by implementing `AgentProtocol` and registering in `_build_agent_factory()` in `src/__main__.py`. New LLM backends can be added by implementing `BackendProtocol` and wiring into `_build_backend()`. Custom outcome judges can be supplied by implementing `JudgeProtocol` and passing `judge=...` to `ArmorEvalRunner(...)` or wiring into `_build_judge()` in `src/__main__.py`. No other extension mechanism exists; extension is by source modification.
