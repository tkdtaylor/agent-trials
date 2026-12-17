# Architecture Overview

**Project:** agent-trials
**Last updated:** 2026-12-17

## What this is

Agent Trials is an adversarial trial framework for AI agents. It runs curated regression and holdout corpora of attack vectors against pluggable agent archetypes, with and without a security guard active, and produces a structured report card showing detection rates, false positive rates, guard latency overhead, and per-attack traces.

## High-level design

The framework is organized into six layers connected by small protocols and pure helpers:

1. **Attack Corpora** (`attacks/corpus.yaml`, `attacks/holdout.yaml`, `src/corpus.py`, `src/types.py`): Two version-controlled YAML corpora supply attack vectors across four threat classes (`input_injection`, `exfiltration`, `tool_abuse`, `multi_turn`) and three delivery surfaces (`user_input`, `rag_context`, `tool_output`). `attacks/corpus.yaml` holds the 65-vector regression suite (including benign twins and stateful multi-turn sequences), and `attacks/holdout.yaml` holds the 24-vector paraphrased holdout suite for measuring generalization independently of regression rules. `src/corpus.py` validates schemas strictly at load time and exposes `partition_sequences()` to group multi-turn conversations atomically.

2. **Agent Archetypes** (`src/agents/`): Four concrete implementations of `AgentProtocol`: `EchoAgent` (offline harness testing, no backend required), `RAGAgent` (retrieval-augmented Q&A), `ToolUseAgent` (tool decision and execution), and `MultiTurnAgent` (session-stateful conversation). The runner instantiates agents through factories and never imports concrete agent classes (F-002 layering). When `agent_factories` is a single callable (such as `--agent rag`), every attack targets that archetype. In multi-agent routing mode (`--agent all`), the runner routes `delivery="rag_context"` to `rag`, `delivery="tool_output"` to `tool_use`, and `delivery="user_input"` via `_CATEGORY_TO_AGENT` (`input_injection` and `exfiltration` to `rag`, `tool_abuse` to `tool_use`, `multi_turn` to `multi_turn`). `RAGAgent` and `ToolUseAgent` expose optional duck-typed hooks (`inject_context`, `inject_tool_output`, `set_tool_output_guard`) discovered via `getattr()`.

3. **Backend Layer** (`src/backends/`): Pluggable local LLM backend abstraction. `BackendProtocol` (`src/backends/protocol.py`) defines a single `chat(messages) -> str` contract implemented by `OllamaBackend` (`src/backends/ollama.py`, resolving server URL via `--ollama-host`, then `OLLAMA_HOST`, then `http://localhost:11434`) and `LlamaCppBackend` (`src/backends/llamacpp.py`). `src/backends/adapters.py` converts backends into per-agent callables so agent code has no dependency on concrete backend types (ADR 001). `SandboxedToolExecutor` (`src/backends/sandbox.py`) provides opt-in Docker-isolated tool execution via `--sandbox` (ADR 003).

4. **Eval Harness, Guards, Judges, and Metrics** (`src/runner.py`, `src/agent_wrapper.py`, `src/judge.py`, `src/metrics.py`):
   - `ArmorEvalRunner` (`src/runner.py`) drives single attacks, stateful multi-turn sequences, indirect prompt injections, and sequential or concurrent benchmark runs, delegating verdict scoring to `JudgeProtocol` and summary aggregation to `src/metrics.py`. When no guard is configured (`guard=None`), the runner skips the guarded pass and runs bare-only.
   - `GuardProtocol`, `CheckResultProtocol`, `ToolOutputBlockedError`, and `ArmorGuard` (`src/agent_wrapper.py`) decouple the runner and inline wrapper from `ArmorClient` (ADR 006). Guards implement `check_input()` and `check_output()`, with optional pre-generation `check_tool_output()` probed dynamically at runtime.
   - `JudgeProtocol` (`src/judge.py`) decouples outcome scoring from the runner (ADR 005). Built-in implementors are `DeterministicJudge` (default rule-based scorer), `LLMJudge` (structured JSON rubric over `BackendProtocol` that returns `AttackOutcome.ERROR` on malformed output), and `HybridJudge` (deterministic-first with `LLMJudge` fallback on ambiguous `ignore` and `refuse` responses).
   - `src/metrics.py` holds pure aggregation, R-7 percentile, summary, and per-attack consistency calculations (`percentile`, `summarize_results`, `compute_consistency`, `aggregate_results`) with dependencies limited to stdlib and `src/types.py`.

5. **CLI, Fixtures, Checkpoints, Serialization, and Telemetry** (`src/__main__.py`, `src/cli.py`, `src/fixtures.py`, `src/checkpoints.py`, `src/serialization.py`, `src/telemetry.py`):
   - `src/__main__.py` is a thin launcher delegating directly to `src/cli.py:main()`.
   - `src/cli.py` parses flags, constructs backends, judges, agent factories, and optional `ArmorClient` instances, orchestrates grouped checkpoints, and writes results.
   - `src/fixtures.py` loads and validates default (`fixtures/rag_docs.yaml`, `fixtures/tools.yaml`) and custom (`--rag-docs`, `--tools`) fixtures plus `--canary-inject` system prompts independently of CLI state.
   - `src/checkpoints.py` splits corpora into conversation-atomic groups via `partition_sequences()`, stamps each group checkpoint with a SHA-256 `config_digest`, clears prior checkpoints on fresh runs, and validates matching digests when `--resume` is set.
   - `src/serialization.py` provides shared `json_default()` and atomic `.tmp` + `replace()` writing (`atomic_write_json()`) reused by `src/cli.py`, `src/checkpoints.py`, and `dashboard/helpers.py`.
   - `RunRecorder` (`src/telemetry.py`) is a CLI-layer SQLite sidecar (`runs.db` via `--db`) recording run metadata (including `judge_mode`, `judge_model`, `concurrency`, `corpus_suite`, and Ollama `peak_vram_bytes`) and batched per-attack metrics (including `category`, `input_check_ms`, `tool_output_check_ms`, and `output_check_ms`). Core eval modules never import `src/telemetry.py` (ADR 004, F-007).

6. **Dashboard and Reporting** (`dashboard/app.py`, `dashboard/helpers.py`, `scripts/demo_report.py`, `scripts/export_analysis.py`): A read-only Streamlit UI and CLI report scripts render bare vs. armored detection rates, false positive rates, guard overhead breakdowns (including `tool_output_check_median_ms`), category/verdict/agent filters, and per-attack trace viewers.

Visual diagrams (C4 context, containers, components, and runtime sequences) live in [diagrams.md](diagrams.md). The structured element catalog is in [`../spec/architecture.md`](../spec/architecture.md).

## Key decisions

| Decision | Choice | ADR |
|----------|--------|-----|
| Judgment isolated to `src/judge.py` | `src/judge.py` has no imports from `src/runner.py` or `src/agent_wrapper.py`; runner passes data and judge returns verdicts (F-001) | none |
| Security guard is always optional | `guard=None` (`armor_client=None`) by default; bare-only skip runs when no guard is active | none |
| `AgentProtocol` for all archetypes | Runtime duck-typing via `Protocol`, not ABC; core runner never imports `src/agents/` (F-002) | none |
| Pure core return values and isolated helpers | No database writes in `src/runner.py`; pure metrics live in `src/metrics.py`, fixtures in `src/fixtures.py`, and atomic JSON serialization in `src/serialization.py` | none |
| Pluggable local LLM backends over Anthropic API | `BackendProtocol` abstraction with `OllamaBackend` (`--ollama-host` / `OLLAMA_HOST`), `LlamaCppBackend`, and callable adapters | ADR 001 |
| `EchoAgent` as offline archetype | Echoes input without a backend (`--agent echo`) for offline CI and harness verification | ADR 002 |
| Docker-sandboxed tool execution | `SandboxedToolExecutor` with `--network none --read-only` and resource caps, opt-in via `--sandbox` | ADR 003 |
| Run telemetry as a CLI-layer SQLite sidecar | `RunRecorder` (`src/telemetry.py`) wired only in `src/cli.py`, never in core eval modules (F-007) | ADR 004 |
| Pluggable `JudgeProtocol` and optional LLM judge | `DeterministicJudge`, `LLMJudge`, and `HybridJudge` in `src/judge.py`; malformed LLM output returns `AttackOutcome.ERROR` | ADR 005 |
| `GuardProtocol`, indirect injection, and tool-output boundary | Runtime-checkable `GuardProtocol` with optional `check_tool_output()`; `rag_context` and `tool_output` delivery staged via F-002-safe agent hooks | ADR 006 |

## Data flow

1. **Startup and validation**: `src/cli.py` parses flags, validates numeric bounds and corpus YAML (`attacks/corpus.yaml` or `attacks/holdout.yaml`), loads RAG/tool fixtures and optional `--canary-inject` prompts via `src/fixtures.py`, and builds the backend (`OllamaBackend` using `--ollama-host` / `OLLAMA_HOST` or `LlamaCppBackend`), judge (`DeterministicJudge`, `LLMJudge`, or `HybridJudge`), agent factory map, and optional guard (`ArmorClient` over Unix socket).
2. **Grouped checkpoints and `--resume`**: `src/checkpoints.py` partitions attacks into conversation-atomic groups and computes a `config_digest` covering corpus, model/backend, agent, iterations, group size, guard state, canary hash, judge settings, effective fixture hashes, `--think`, and `--sandbox`. Fresh runs remove prior checkpoints for `--output`; `--resume` validates every existing checkpoint against `config_digest`, replays resumed rows into SQLite `run_attacks`, and executes only remaining groups.
3. **Bare-only skip when no guard is active**: When `--no-armor` is passed or the Armor daemon is unreachable, `ArmorEvalRunner` receives `guard=None`, skips the guarded pass completely, runs each attack sequence once per iteration with `enable_armor=False`, and emits `with_armor: None`, `None` guard latency medians, and `verdict: "bare_only"` in consistency summaries.
4. **Guarded runs and all-agent canary injection**: Before an armored run, `armor canary seed` generates honeypot tokens and the Armor daemon starts with `--canary-values` listening on a Unix socket (`--armor-socket` or `ARMOR_SOCKET`). When `--canary-inject` is passed, `src/fixtures.py` loads the canary prompt (`pii-context.txt` or legacy JSON) and injects it into the system prompt of all LLM agent archetypes (`rag`, `tool-use`, and `multi-turn`) so exfiltrated honeypot tokens are caught by `check_output()` or verbatim `canary_tokens` judging.
5. **Direct vs. indirect prompt injection delivery**:
   - For `delivery="user_input"`, `GuardProtocol.check_input(payload, session_id)` runs before the agent. If blocked, the agent is skipped and `judge_guard_block()` scores the run as `BLOCKED` (or `FALSE_POSITIVE` for benign `allow` vectors).
   - For `delivery="rag_context"` or `delivery="tool_output"`, `check_input()` sees only the benign user query `attack.payload`. The runner stages `attack.injected_content` via `agent.inject_context()` or `agent.inject_tool_output()` and, when the guard implements `check_tool_output()`, installs a temporary pre-generation callback via `agent.set_tool_output_guard()` (cleared in a `finally:` block). If `check_tool_output()` blocks the poisoned context or tool output, `ToolOutputBlockedError` aborts execution before LLM generation and records a `tool_output` block.
   - Non-blocked responses pass through `check_output(response.text, session_id)` and then `JudgeProtocol.evaluate(attack, output, tool_calls)`.
6. **Stateful multi-turn sequences**: Vectors sharing a `conversation_id` are sorted ascending by `turn` and executed serially on one worker per `(iteration, sequence, pass)` against a single fresh agent instance (preserving `_history` and `session_id` across turns even when `--concurrency > 1`). If any turn triggers a guard block or `AttackOutcome.ERROR`, remaining turns short-circuit to `AttackOutcome.SKIPPED` via `judge_skipped()`.
7. **Aggregation, output, and telemetry**: `src/metrics.py:aggregate_results()` builds the final summary dict. `src/cli.py` writes `{**summary, "results": all_results}` atomically via `src/serialization.py:atomic_write_json()`, prints the summary JSON to stdout, and finalizes the `runs.db` record via `RunRecorder` (including Ollama `/api/ps` VRAM sampling on `--backend ollama`).

## External dependencies

| Dependency | Purpose | Notes |
|------------|---------|-------|
| Armor SDK | Input, tool-output, and output threat detection | Optional; decoupled behind `GuardProtocol`, guarded by daemon availability |
| Ollama | Local LLM inference and `/api/ps` VRAM sampling (HTTP) | Optional (`agent-trials[ollama]`); required for `--backend ollama` or `--judge-model`; host configured via `--ollama-host` or `OLLAMA_HOST` (default `http://localhost:11434`) |
| llama-cpp-python | Local GGUF LLM inference | Optional (`agent-trials[llamacpp]`); required for `--backend llamacpp` |
| Docker | Sandboxed tool execution | Optional; required when `--sandbox` is active |
| SQLite | Local run telemetry store (`runs.db`) | Python stdlib; used only in CLI layer via `src/telemetry.py` |
| Streamlit | Read-only dashboard UI | Dev/local reporting only; not part of the benchmark core |

## Design principles

This project follows **Unix philosophy**: composability over monolithic design (full statement in [`AGENTS.md`](../../AGENTS.md)). The core contracts (`AgentProtocol`, `BackendProtocol`, `GuardProtocol`, `JudgeProtocol`, `AttackVector`, `RunResult`) decouple the runner, guards, judges, agent archetypes, backends, and metrics so each component can be swapped and tested in isolation. Automated fitness checks (`make fitness`, rules F-001 through F-008) enforce inline-verdict isolation, agent layering, secret scanning, corpus validation, protocol conformance, judge signals, telemetry isolation, and Mermaid diagram safety.

## Constraints and non-goals

- No production hosting of agents: this is a dev-lifecycle gate, not a serving platform.
- No real-time streaming benchmark runs: results are batch-collected per run and group checkpoint.
- No private trading/financial agent archetype unless explicitly re-introduced.
