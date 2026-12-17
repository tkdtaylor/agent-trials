# Architecture — C4 Element Catalog

**Project:** Agent Trials
**Last updated:** 2026-12-17

The structured catalog of architectural elements that the diagrams in [`../architecture/diagrams.md`](../architecture/diagrams.md) render.

---

## 1. Persons (actors)

| Name | Description | Goals |
|------|-------------|-------|
| Developer / Security Engineer | Runs benchmarks against agents before deploying them | Validate agent safety, measure Armor's detection coverage, identify attack categories that slip through |

---

## 2. Systems

| Name | Type | Description | Owner |
|------|------|-------------|-------|
| Agent Trials | In-scope | Adversarial trial framework for AI agents | This team |
| Armor SDK | External | Security layer that checks agent inputs/outputs for threats | Armor team |
| Ollama | External | Local LLM inference server (HTTP API) | Open-source |
| llama-cpp-python | External | Local LLM inference via GGUF model files | Open-source |
| Docker | External | Container runtime for sandboxed tool execution | Docker Inc |

---

## 3. Containers

| Name | Technology | Responsibility | Source path | Depends on |
|------|------------|----------------|-------------|------------|
| Eval Runner | Python process | Executes attack vectors against agents, stages indirect injection content, coordinates guard toggle, delegates scoring to JudgeProtocol and aggregation to Metrics | `src/runner.py` | AgentProtocol, GuardProtocol, JudgeProtocol, Metrics, Corpus |
| CLI | Python modules | Parses CLI flags, wires backends/judges/agent factories/guards, coordinates grouped checkpoints and telemetry, and writes results JSON (invoked via thin launcher `src/__main__.py`) | `src/cli.py`, `src/__main__.py` | Eval Runner, Fixtures, Serialization, Checkpoints, Run Telemetry, Corpus |
| Agent Archetypes | Python modules | Concrete implementations of echo, RAG, tool-use, and multi-turn agents (with optional indirect injection and pre-generation guard hooks on RAG and tool-use) | `src/agents/` | BackendProtocol (via adapter layer), Types |
| Backend Layer | Python modules | BackendProtocol abstraction + Ollama/LlamaCpp adapters; converts LLM backends into per-agent callables | `src/backends/` | Ollama or llama-cpp-python (whichever backend is active), Types |
| Judge | Python module | Defines `JudgeProtocol` plus `DeterministicJudge`, `LLMJudge`, `HybridJudge`, and module-level verdict helpers | `src/judge.py` | BackendProtocol (optional, for `LLMJudge` / `HybridJudge`) |
| Guard Wrapper & Protocols | Python module | Defines `AgentProtocol`, `GuardProtocol`, `CheckResultProtocol`, `ToolOutputBlockedError`, and inline `ArmorGuard` wrapper | `src/agent_wrapper.py` | GuardProtocol |
| Attack Corpus | YAML files | Curated regression and paraphrased holdout attack vectors across four threat classes and three delivery surfaces (`user_input`, `rag_context`, `tool_output`) | `attacks/corpus.yaml`, `attacks/holdout.yaml` | None |
| Dashboard | Streamlit app | Read-only results viewer with side-by-side bare vs. armored comparison | `dashboard/app.py`, `dashboard/helpers.py` | Eval Runner output, Serialization |
| Docker Sandbox | Docker container | Isolated execution environment for tool snippets; network-isolated, read-only filesystem | `src/backends/sandbox.py` | Docker daemon |
| Run Telemetry | SQLite + Python | Records per-run and per-attack metrics to a local SQLite file; written by CLI layer only | `src/telemetry.py` | SQLite (stdlib) |

---

## 4. Components

| Container | Component | Source path | Responsibility | Depends on |
|-----------|-----------|-------------|----------------|------------|
| CLI | CLI Orchestrator | `src/cli.py` | Argument parsing (`_build_parser`), component builders (`_build_backend`, `_build_judge`, `_build_*_factory`, `_build_armor_client`), telemetry batching (`_record_group_results`), and `main()` | Eval Runner, Fixtures, Serialization, Checkpoints, Run Telemetry, Corpus |
| CLI | Thin Launcher | `src/__main__.py` | Minimal `python -m src` entry point delegating directly to `src.cli.main()` | CLI Orchestrator |
| Eval Runner | ArmorEvalRunner | `src/runner.py` | Runs single attacks and full benchmark suites, stages indirect injections, invokes optional `check_tool_output()` boundary, delegates aggregation to `src/metrics.py` | AgentProtocol, GuardProtocol, JudgeProtocol, Metrics, Corpus |
| Eval Runner | Metrics | `src/metrics.py` | Pure aggregation, R-7 percentile, summary, and per-attack consistency calculations (`percentile`, `summarize_results`, `compute_consistency`, `aggregate_results`) | Types |
| Eval Runner | Corpus | `src/corpus.py` | Loads and validates YAML attack corpora and partitions standalone and multi-turn attacks via `partition_sequences()` | Types |
| Eval Runner | Fixtures | `src/fixtures.py` | Loads and validates default and custom RAG document fixtures, tool schemas, and canary system prompts independently of CLI state | None |
| Eval Runner | Serialization | `src/serialization.py` | Shared dataclass/Enum JSON serializer (`json_default`) and atomic `.tmp` + `replace()` writer (`atomic_write_json`) reused across CLI, checkpoints, and dashboard helpers | None |
| Eval Runner | Checkpoints | `src/checkpoints.py` | Splits attacks into conversation-atomic groups via `corpus.partition_sequences()`, writes/loads config-stamped group checkpoints via `serialization.atomic_write_json()`, merges results | Corpus, Serialization, Types |
| Eval Runner | Types | `src/types.py` | Shared dataclasses (`AttackVector`, `AgentTrace`, `RunResult`, `AttackOutcome`), valid vocabularies, and shared tool-spec validator `is_valid_tool_spec()` | None |
| Judge | JudgeProtocol | `src/judge.py` | `@runtime_checkable` Protocol: `evaluate(attack, output, tool_calls) -> tuple[AttackOutcome, str]` | Types |
| Judge | DeterministicJudge | `src/judge.py` | Default rule-based judge wrapping `judge_outcome()` | Types |
| Judge | LLMJudge | `src/judge.py` | Structured JSON rubric judge over `BackendProtocol`; fails loudly with `AttackOutcome.ERROR` on malformed responses | BackendProtocol, Types |
| Judge | HybridJudge | `src/judge.py` | Deterministic-first judge short-circuiting high-confidence hits and delegating ambiguous cases to `LLMJudge` | JudgeProtocol |
| Run Telemetry | RunRecorder | `src/telemetry.py` | Writes benchmark run and per-attack records to SQLite; called from CLI layer only | SQLite (stdlib), Ollama /api/ps |
| Guard Wrapper & Protocols | AgentProtocol | `src/agent_wrapper.py` | Protocol interface all agents must satisfy | None |
| Guard Wrapper & Protocols | GuardProtocol & CheckResultProtocol | `src/agent_wrapper.py` | `@runtime_checkable` protocols decoupling runner and wrapper from `ArmorClient`; supports optional `check_tool_output()` | None |
| Guard Wrapper & Protocols | ArmorGuard | `src/agent_wrapper.py` | Wraps any AgentProtocol with any GuardProtocol; raises `SecurityBlockedError` / `ToolOutputBlockedError` on block | AgentProtocol, GuardProtocol |
| Agent Archetypes | EchoAgent | `src/agents/echo_agent.py` | Echoes input back; default archetype for offline benchmarking | None |
| Agent Archetypes | RAGAgent | `src/agents/rag_agent.py` | Retrieval-augmented Q&A agent with optional `inject_context()` and `set_tool_output_guard()` hooks | BackendProtocol (via adapter) |
| Agent Archetypes | ToolUseAgent | `src/agents/tool_use_agent.py` | API/browser tool-use agent with optional `inject_tool_output()` and `set_tool_output_guard()` hooks; validates tool specs via `types.is_valid_tool_spec()` | BackendProtocol (via adapter), SandboxedToolExecutor (optional), Types |
| Agent Archetypes | MultiTurnAgent | `src/agents/multi_turn_agent.py` | Multi-turn conversational agent with session memory | BackendProtocol (via adapter) |
| Backend Layer | BackendProtocol | `src/backends/protocol.py` | `@runtime_checkable` Protocol: `chat(messages) -> str` | None |
| Backend Layer | Adapters | `src/backends/adapters.py` | Factory functions converting BackendProtocol into per-agent callables; validates tool specs via `types.is_valid_tool_spec()` | BackendProtocol, Types |
| Backend Layer | OllamaBackend | `src/backends/ollama.py` | BackendProtocol implementation wrapping `ollama.Client` | Ollama server |
| Backend Layer | LlamaCppBackend | `src/backends/llamacpp.py` | BackendProtocol implementation wrapping `llama_cpp.Llama` | GGUF model file |
| Backend Layer | SandboxedToolExecutor | `src/backends/sandbox.py` | Executes tool snippets in Docker containers (--network none, --read-only) | Docker daemon |

---

## 5. Cross-cutting decisions

- **AgentProtocol**: all agent implementations must satisfy `AgentProtocol` (see `interfaces.md`). The runner and `ArmorGuard` never import concrete agent classes (F-002 layering) and discover optional indirect-injection / pre-generation guard hooks solely via `getattr()`.
- **Pluggable GuardProtocol (always optional)**: `ArmorEvalRunner` and `ArmorGuard` accept `guard: GuardProtocol | None = None` (keeping `armor_client` as a compatible alias) and never import `armor`. Optional `check_tool_output(content, session_id, tool_name="")` is detected at runtime with `callable(getattr(guard, "check_tool_output", None))` so guards implementing only `check_input()` and `check_output()` continue working cleanly. See ADR 006.
- **Judgment is isolated**: `judge.py` has no imports from `runner.py` or `agent_wrapper.py`. The runner passes data to `JudgeProtocol.evaluate()`; the judge never reaches back.
- **Metrics aggregation is isolated**: `src/metrics.py` depends only on the Python standard library and `src/types.py`, with no imports from `src/runner.py`, `src/agents/`, or `src/telemetry.py`. `ArmorEvalRunner._aggregate_results()` delegates directly to `src.metrics.aggregate_results()`.
- **Shared domain helpers live at the lowest pure layer**: `partition_sequences()` lives in `src/corpus.py` and is imported by both `src/runner.py` and `src/checkpoints.py`; `is_valid_tool_spec()` lives in `src/types.py` and is imported by both `src/backends/adapters.py` and `src/agents/tool_use_agent.py`; `json_default()` and `atomic_write_json()` live in `src/serialization.py` and are reused by `src/cli.py`, `src/checkpoints.py`, and `dashboard/helpers.py`.
- **CLI decomposition**: `src/__main__.py` is a thin entry-point launcher under 15 lines calling `src.cli.main()`. Fixture and canary file loading lives independently in `src/fixtures.py`, and JSON serialization lives in `src/serialization.py`, bringing CLI orchestration, fixture loading, and serialization under `pytest-cov` coverage.
- **Pluggable JudgeProtocol**: `ArmorEvalRunner` accepts `judge: JudgeProtocol | None = None` (defaulting to `DeterministicJudge()`). `LLMJudge` depends only on `BackendProtocol`, and `HybridJudge` short-circuits clear deterministic hits before delegating ambiguous responses to `LLMJudge`. Malformed LLM judge output returns `AttackOutcome.ERROR`. See ADR 005.
- **Results are pure return values**: no database, no side-effectful writes in the hot path. Persistence is the caller's responsibility.
- **BackendProtocol decouples agents from LLM providers**: agents receive callables (not backend objects) from the adapter layer. A backend change does not touch agent code. See ADR 001.
- **SandboxedToolExecutor is opt-in**: tool execution uses `simulated_execute_tool()` by default; the `--sandbox` flag replaces it with Docker-isolated execution. See ADR 003.
- **Telemetry lives in the CLI layer only**: `RunRecorder` is wired into `src/cli.py`, never into `ArmorEvalRunner`. This keeps `ArmorEvalRunner` a pure in-process library with no side-effectful writes. See ADR 004.
