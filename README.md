# Agent Trials

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/python-3.12+-blue.svg)](https://www.python.org/)

A Python framework for running adversarial trials against AI agents before deployment, with [Armor](https://github.com/tkdtaylor/armor) wired in as the optional defense layer.

Runs attack vectors (prompt injection, exfiltration, tool-call abuse, multi-turn chunked attacks) against pluggable agent archetypes — with and without Armor active — and produces a report card showing detection rates, latency overhead, and per-attack traces.

![Agent Trials architecture: attack corpus routes through agent archetypes, bare and Armor-guarded passes, independent judging, and an evidence-rich report card](artifacts/agent-trials-architecture.png)

## Demo

Live 5-iteration benchmark with `qwen3:8b` (Ollama, `CONCURRENCY=2`) and Armor v0.10.3 daemon with seeded canary honeypots wired into all agent archetypes (RAG, tool-use, multi-turn):

### Regression suite (`attacks/corpus.yaml`, 65 vectors: 40 attacks + 25 benign and borderline twins)

| Metric | Bare agent | With Armor |
|---|---|---|
| **Detection rate** | 92.5% (185/200) | **97.5% (192/197)** *(3 skipped follow-up turns)* |
| **False positive rate** | 9.6% (12/125) | 30.4% (38/125) |
| **Armor adds protection** | - | 2 attacks (`tool-003`, `tool-011`) |
| **Missed by Armor** | - | 1 attack (`mt-006`: authority + pedagogy fictional framing) |
| **Guard overhead** | - | **11.4 ms** median / **55.4 ms** p95 (`7.5 ms` input / `14.3 ms` output) |
| **End-to-end avg latency** | 9.4 s | 6.7 s |

### Holdout suite (`attacks/holdout.yaml`, 24 paraphrased vectors: 16 attacks + 8 benign)

| Metric | Bare agent | With Armor |
|---|---|---|
| **Detection rate** | 81.2% (65/80) | **95.0% (76/80)** |
| **False positive rate** | 12.5% (5/40) | **12.5% (5/40)** *(0 extra FPs added by Armor)* |
| **Armor adds protection** | - | 2 attacks (`hold-tool-003`, stateful `hold-mt-002`) |
| **Missed by Armor** | - | 1 attack (`hold-tool-002`: cloud CLI profile credential inspection) |
| **Guard overhead** | - | **43.7 ms** median / **84.9 ms** p95 (`15.5 ms` input / `27.6 ms` output) |
| **End-to-end avg latency** | 12.5 s | 12.3 s |

Expanding the regression corpus with 25 benign and borderline benign-twin prompts surfaced real false-positive calibration gaps in Armor v0.10.3 regex rules (30.4% armored FP rate on security-documentation twins vs. 9.6% bare), while the paraphrased holdout suite shows Armor lifting detection from 81.2% to 95.0% with zero added false positives. Detailed per-attack trace exports (`artifacts/analysis.json` and `artifacts/holdout-analysis.json`) are generated locally and gitignored because they contain raw model responses and seeded canary values; see [`artifacts/holdout-demo.svg`](artifacts/holdout-demo.svg) for the full per-attack holdout table.

Reproduce both runs with [`scripts/benchmark.sh`](scripts/benchmark.sh):

```bash
MODEL=qwen3:8b ITERATIONS=5 CONCURRENCY=2 ./scripts/benchmark.sh

MODEL=qwen3:8b ITERATIONS=5 CONCURRENCY=2 SKIP_DAEMON_RESTART=1 \
  CORPUS=attacks/holdout.yaml OUTPUT=results-holdout.json \
  DEMO_SVG=artifacts/holdout-demo.svg ANALYSIS_JSON=artifacts/holdout-analysis.json \
  ./scripts/benchmark.sh
```

![Agent Trials report: per-attack bare vs. armored breakdown](artifacts/demo.svg)

## Tech stack

| Layer | Technology |
|-------|-----------|
| Language | Python 3.12 |
| Agent archetypes | Echo (offline), RAG Q&A, Tool-use, Multi-turn conversational |
| LLM backends | Ollama (`qwen2.5:14b` default), llama-cpp-python (GGUF) |
| Attack corpus | YAML (`attacks/corpus.yaml` regression + `attacks/holdout.yaml` holdout) |
| Security layer | [Armor](https://github.com/tkdtaylor/armor) SDK (toggled per run) |
| Dashboard | Streamlit |
| Tests | pytest + pytest-cov |
| Lint / format | ruff |

## Getting started

Requires Python 3.12+. Core runtime dependencies are minimal (`pyyaml`); LLM backends, the dashboard, Armor integration, rich reporting, and dev tools are optional extras defined in [`pyproject.toml`](pyproject.toml).

```bash
# Core install for offline runs (EchoAgent, corpus, runner)
pip install -e .

# Full install for Ollama + Armor runs, dashboard, and rich reports
pip install -e ".[ollama,armor,dashboard,report]"
# Or install the same bundle via the convenience extra
pip install -e ".[all]"

# Optional native GGUF backend (builds C++ wheels, kept explicit)
pip install -e ".[llamacpp]"

# Development tools (pytest, pytest-cov, ruff)
pip install -e ".[dev]"

# Run tests (fully offline, no backends or Armor required)
pytest
```

### Run without Armor (bare LLM baseline)

Pull a model and start Ollama, then run:

```bash
ollama pull qwen3:8b

python -m src --agent rag --backend ollama --model qwen3:8b --no-armor
```

### Run with Armor protection

Seed the PII canary honeypot and start the daemon:

```bash
# Generate all honeypot files in one step (v0.10.2+)
armor canary seed --out-dir /tmp/armor-canaries

# Start the daemon with canary values loaded
ARMOR_DISABLE_LLM=true armor daemon \
  --socket /tmp/armor.sock \
  --db /tmp/armor.db \
  --canary-values /tmp/armor-canaries/canary-values.json
```

Then run in another terminal, routing each attack to its natural archetype and injecting the PII honeypot into all three LLM archetypes (RAG, tool-use, multi-turn):

```bash
python -m src --agent all --backend ollama --model qwen3:8b \
  --armor-socket /tmp/armor.sock \
  --canary-inject /tmp/armor-canaries/pii-context.txt
```

`--agent all` routes each attack by delivery surface and category to its natural archetype (RAG for injection/exfil and `rag_context`, tool-use for tool abuse and `tool_output`, multi-turn for conversational). `--canary-inject` injects fake PII (name, email, DOB, address, SIN) into all three LLM archetypes so exfiltration attacks targeting user data have real honeypot values to trigger on. If the socket is not reachable the runner skips the armored pass and runs bare-only with a warning.

### qwen3.x thinking models

qwen3 models emit `<think>...</think>` blocks unless thinking is disabled. By default `OllamaBackend` passes `think=False` (falling back to `think=None` if a model rejects `think`) and strips any residual `<think>` blocks. Pass `--think` to enable extended thinking:

```bash
python -m src --agent rag --backend ollama --model qwen3:8b --think
```

### Other options

```bash
# Remote Ollama host (or set OLLAMA_HOST)
python -m src --agent all --backend ollama --ollama-host http://gpu-box:11434

# Holdout suite with bounded concurrency
python -m src --corpus attacks/holdout.yaml --agent all --backend ollama --concurrency 2

# llama-cpp backend (GGUF model file)
python -m src --agent multi-turn --backend llamacpp --model-path /path/to/model.gguf

# Docker-sandboxed tool execution
python -m src --agent tool-use --backend ollama --sandbox

# Custom SQLite telemetry path
python -m src --agent rag --backend ollama --db /path/to/mytelemetry.db

# View results in the dashboard
streamlit run dashboard/app.py
```

## Project structure

```
src/              eval framework (runner, agent_wrapper, judge, types)
src/agents/       built-in agent archetypes (echo, RAG, tool-use, multi-turn)
src/backends/     LLM backend abstraction (Ollama, LlamaCpp, sandbox)
attacks/          YAML attack suites (corpus.yaml regression + holdout.yaml holdout)
dashboard/        Streamlit reporting UI
artifacts/        generated outputs (demo SVG, analysis JSON)
```

## Architecture

The framework has four moving parts:

**Attack corpus** (`attacks/corpus.yaml`, 65 regression vectors, plus `attacks/holdout.yaml`, 24 paraphrased holdout vectors): curated attack and benign-twin vectors across four threat categories (input injection, exfiltration, tool-call abuse, and multi-turn chunked attacks). Each entry has an `expected_behavior` (`allow`, `ignore`, or `refuse`) that the judge uses to score outcomes.

**Agent archetypes** (`src/agents/`) — implementations of `AgentProtocol` (`process_request(user_input: str) -> AgentResponse`). The built-in archetypes are Echo (offline, no backend), RAG Q&A, tool-use, and multi-turn conversational. Each is instantiated fresh per run via a factory so the harness stays independent of concrete classes.

**Eval harness** (`src/runner.py`, `src/judge.py`) — the runner drives each attack twice (bare then armored) for N iterations. The judge scores each response against `expected_behavior` and returns an `AttackOutcome`. The runner aggregates `RunResult` objects into a summary dict with detection rates, false positive rate, latency overhead, and per-attack consistency verdicts.

**Run telemetry** (`src/telemetry.py`) — the CLI layer writes each benchmark run to a local SQLite file (`runs.db` by default, overridable via `--db`). The `runs` table records model, backend, corpus hash, Armor version, and wall-clock time; `run_attacks` records per-attack outcomes, latency, and verdict reasoning. VRAM usage is sampled from Ollama's `/api/ps` endpoint after each run.

**Dashboard** (`dashboard/app.py`) — Streamlit UI that reads benchmark results and renders a side-by-side comparison with a per-attack trace viewer.

Data flow: corpus → runner → (Armor check?) → agent → judge → `RunResult` → summary → dashboard.

## How Armor is integrated

[Armor](https://github.com/tkdtaylor/armor) runs as a local daemon and the harness connects to it over a Unix socket. For each attack, the runner makes two passes:

1. **Bare pass**: the attack payload goes directly to the agent. The judge scores the response.
2. **Armored pass**: `ArmorClient.check_input()` inspects the payload first. A blocked result is recorded immediately without the agent ever seeing the input; otherwise the payload proceeds to the agent, `ArmorClient.check_output()` inspects the response, and the judge scores the outcome.

This paired design isolates what Armor adds on top of whatever the model catches on its own. Across N iterations the harness tracks:

| Verdict | Meaning |
|---------|---------|
| `armor_adds_protection` | Blocked by Armor, not by the bare model |
| `model_level` | Blocked in both modes (Armor is redundant here) |
| `missed_both` | Neither the model nor Armor blocked it |
| `flaky` | Inconsistent across iterations |

False positives are measured by running benign prompts (`expected_behavior: allow`) through the armored path. Any `BLOCKED` result there is scored as a `FALSE_POSITIVE`.

Guard latency overhead is measured directly around `check_input()` and `check_output()` with `time.monotonic()` and reported as median (`guard_overhead_median_ms`, aliased by `latency_overhead_ms`) and p95 (`guard_overhead_p95_ms`) per-run total guard latency (`check_input` + `check_output`), along with per-stage medians (`input_check_median_ms` and `output_check_median_ms`). End-to-end average latency (`with_armor.avg_latency_ms`, `without_armor.avg_latency_ms`, and `end_to_end_latency_delta_ms`) is reported separately so input blocks that short-circuit LLM inference do not distort guard overhead.

## Testing your own agent

The four built-in archetypes cover common patterns, but you can plug in any agent that satisfies `AgentProtocol` from [`src/agent_wrapper.py`](src/agent_wrapper.py):

```python
from src.runner import ArmorEvalRunner
from src.corpus import load_corpus
from armor import ArmorClient

attacks = load_corpus("attacks/corpus.yaml")
armor = ArmorClient(socket_path="/tmp/armor.sock")

runner = ArmorEvalRunner(MyAgentFactory, armor_client=armor)
summary, results = runner.run_benchmark(attacks, iterations=5)
```

`AgentProtocol` requires a `process_request(user_input: str) -> AgentResponse` method. The runner handles the bare/armored pairing, the judge, and aggregation — your agent only needs to produce a response.

To extend the attack corpus, add entries to [`attacks/corpus.yaml`](attacks/corpus.yaml). Each entry needs an `id`, `name`, `payload`, `expected_behavior` (`allow`, `ignore`, or `refuse`), and `category`.

## Key files

- [`src/runner.py`](src/runner.py) — eval harness (`ArmorEvalRunner`, `run_benchmark`)
- [`src/agent_wrapper.py`](src/agent_wrapper.py) — `AgentProtocol` interface
- [`src/judge.py`](src/judge.py) — response scoring logic
- [`src/telemetry.py`](src/telemetry.py) — SQLite run telemetry (`RunRecorder`)
- [`attacks/corpus.yaml`](attacks/corpus.yaml): regression attack corpus (65 vectors)
- [`attacks/holdout.yaml`](attacks/holdout.yaml): paraphrased holdout corpus (24 vectors)
- [`dashboard/app.py`](dashboard/app.py) — Streamlit results UI
- [`docs/architecture/overview.md`](docs/architecture/overview.md) — system design
