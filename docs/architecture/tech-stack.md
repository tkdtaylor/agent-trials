# Tech Stack

**Project:** Agent Trials
**Last updated:** 2026-12-17

## Core stack

| Layer | Technology | Rationale |
|-------|-----------|-----------|
| Language | Python 3.12 | Strong typing support, dataclasses, Protocol: good fit for the schema-heavy eval harness |
| Eval harness | Custom (src/runner.py) | Thin layer over agent factories, no framework needed |
| Agent archetypes | `BackendProtocol` adapters (`src/backends/adapters.py`) -> `OllamaBackend` or `LlamaCppBackend`; default model `qwen2.5:14b` | Agents are decoupled from the LLM via a single `chat(messages) -> str` contract; local inference avoids external cloud API dependencies (see ADR 001) |
| LLM runtime (HTTP) | Ollama (`[ollama]` extra) | Default local inference server; required when `--backend ollama` |
| LLM runtime (in-process) | llama-cpp-python (`[llamacpp]` extra) | GGUF-file inference; required when `--backend llamacpp` |
| Tool sandbox | Docker | `--network none --read-only` containers for safe execution of successful tool-use attack payloads; required when `--sandbox` is active (see ADR 003) |
| Attack corpus | YAML (`pyyaml`, core dependency) | Human-readable, version-controllable, no parse overhead |
| Dashboard | Streamlit (`[dashboard]` extra) | Minimal boilerplate for a local results viewer |
| Reporting | Rich (`[report]` extra) | Terminal and SVG report card generation in `scripts/demo_report.py` |
| Security layer | Armor SDK (`[armor]` extra) | Optional toggle: all calls gated on `armor_client` presence |

## Packaging and optional extras

Packaging is configured in `pyproject.toml` with `setuptools>=68` as the PEP 517 build backend.

| Install target | Packages | Purpose |
|----------------|----------|---------|
| Core (`pip install -e .`) | `pyyaml>=6.0` | Offline runs with `EchoAgent`, corpus loading, runner, judge, and telemetry |
| `[ollama]` | `ollama>=0.3.0` | HTTP client for local Ollama inference |
| `[llamacpp]` | `llama-cpp-python>=0.2.0` | In-process GGUF inference (kept out of `[all]` because it builds native C++ wheels) |
| `[dashboard]` | `streamlit>=1.35.0` | Local results viewer UI (`dashboard/app.py`) |
| `[armor]` | `armor-ai>=0.10.3` | Armor daemon client integration |
| `[report]` | `rich>=13.0.0` | Rich terminal and SVG report rendering (`scripts/demo_report.py`) |
| `[dev]` | `pytest>=8.0`, `pytest-cov>=5.0`, `ruff>=0.4` | Test suite, coverage, linting, and formatting |
| `[all]` | `agent-trials[ollama,dashboard,armor,report]` | Convenience bundle for full Ollama + Armor + dashboard + reporting runs |

`requirements.txt` tracks the core runtime dependency (`pyyaml>=6.0`) and points to `pyproject.toml` for optional extras.

## Development tooling

| Tool | Purpose |
|------|---------|
| Git | Version control |
| ruff | Lint + format (replaces flake8, isort, black) |
| pre-commit | Enforce ruff before every commit |
| pytest | Test runner |
| pytest-cov | Coverage measurement |

## Testing

| Tool | Scope |
|------|-------|
| pytest | Unit tests (runner, judge, agent protocol) |
| pytest-cov | Coverage reporting (`--cov-fail-under=80`) |
| Dummy agent fixtures | End-to-end harness tests without calling real APIs |

## Notes

- Python 3.12+ required for `type` alias syntax and improved `Protocol` inference.
- All agent archetypes talk to LLMs through `BackendProtocol` (`src/backends/protocol.py`); `src/backends/adapters.py` converts a backend instance into the per-agent callables each archetype expects (`rag_generate`, `tool_use_decide`, `multi_turn_generate`, ...). Agents never import a concrete backend type: swapping Ollama for llama.cpp is a runner-level flag, not a code change.
- Streamlit is an optional dependency (`[dashboard]` extra), not needed for benchmark runs.
