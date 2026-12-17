# Architecture Diagrams

**Project:** Agent Trials
**Last updated:** 2026-12-17

C4-structured Mermaid diagrams. See [overview.md](overview.md) for prose context and [`../spec/architecture.md`](../spec/architecture.md) for the structured element catalog these diagrams render.

---

## 1. System Context

```mermaid
C4Context
    title System Context for Agent Trials

    Person(dev, "Developer / Security Engineer", "Runs adversarial benchmarks before deploying agents")
    System(agent_trials, "Agent Trials", "Adversarial trial framework for AI agents")
    System_Ext(armor_sdk, "Armor SDK", "Input, tool-output, and output threat detection")
    System_Ext(ollama, "Ollama", "Local LLM inference server")
    System_Ext(docker, "Docker", "Container runtime for sandboxed tool execution")

    Rel(dev, agent_trials, "Runs benchmarks, views dashboard")
    Rel(agent_trials, armor_sdk, "Checks inputs, tool outputs, and outputs", "GuardProtocol / SDK calls")
    Rel(agent_trials, ollama, "LLM chat completions", "HTTP")
    Rel(agent_trials, docker, "Sandboxed tool runs", "docker run")
```

---

## 2. Containers

```mermaid
C4Container
    title Container view of Agent Trials

    Person(dev, "Developer")

    System_Boundary(boundary, "Agent Trials") {
        Container(cli, "CLI", "Python", "src/cli.py and src/__main__.py: parses flags, loads fixtures, manages checkpoints, writes JSON and telemetry")
        Container(runner, "Eval Runner", "Python", "Drives direct, indirect, and stateful multi-turn runs, coordinates guard toggle, aggregates results via src/metrics.py")
        Container(agents, "Agent Archetypes", "Python", "Echo, RAG, tool-use, multi-turn implement AgentProtocol plus optional indirect-injection hooks")
        Container(backends, "Backend Layer", "Python", "BackendProtocol + Ollama/LlamaCpp adapters; converts LLMs into agent callables")
        Container(sandbox, "SandboxedToolExecutor", "Python + Docker", "Executes tool snippets in Docker (--network none, --read-only)")
        Container(guard, "GuardProtocol + ArmorGuard", "Python", "Pluggable guard protocol and inline wrapper checking input, optional tool output, and output")
        Container(judge, "Judge", "Python", "JudgeProtocol: DeterministicJudge, LLMJudge, HybridJudge")
        Container(corpus, "Attack Corpora", "YAML", "attacks/corpus.yaml (regression) and attacks/holdout.yaml (holdout) across four threat classes and three delivery surfaces")
        Container(dashboard, "Dashboard", "Streamlit", "Read-only results viewer")
        Container(telemetry, "Run Telemetry", "Python + SQLite", "RunRecorder (src/telemetry.py) writes per-run and per-attack metrics to runs.db")
    }

    System_Ext(armor_sdk, "Armor SDK")
    System_Ext(ollama, "Ollama")
    System_Ext(docker_rt, "Docker")

    Rel(dev, cli, "Invokes")
    Rel(dev, dashboard, "Views results")
    Rel(cli, corpus, "Loads corpora")
    Rel(cli, runner, "Drives benchmark groups")
    Rel(cli, telemetry, "Records runs via RunRecorder")
    Rel(runner, agents, "Instantiates via factory")
    Rel(runner, guard, "Invokes via GuardProtocol")
    Rel(runner, judge, "Calls JudgeProtocol.evaluate()")
    Rel(judge, backends, "LLM rubric calls (optional)")
    Rel(guard, armor_sdk, "check_input / check_tool_output / check_output")
    Rel(agents, backends, "Receives callables from adapter layer")
    Rel(backends, ollama, "chat completions (OllamaBackend)")
    Rel(agents, sandbox, "Tool execution (--sandbox mode)")
    Rel(sandbox, docker_rt, "docker run")
    Rel(telemetry, ollama, "GET /api/ps (VRAM sampling)", "HTTP")
```

---

## 3. Components: CLI, Eval Harness, and Backend Layer

```mermaid
C4Component
    title Component view of CLI, Eval Harness, and Backend Layer

    Container_Boundary(cli_boundary, "CLI and Persistence") {
        Component(launcher, "Thin Launcher", "src/__main__.py", "Minimal python -m src entry point delegating to src/cli.py")
        Component(cli_mod, "CLI Orchestrator", "src/cli.py", "Flag parsing, backend/judge/agent/guard builders, group loop, telemetry batching")
        Component(fixtures_mod, "Fixtures", "src/fixtures.py", "Loads and validates RAG docs, tool schemas, and canary system prompts")
        Component(checkpoints_mod, "Checkpoints", "src/checkpoints.py", "Config-stamped group checkpoints and --resume validation")
        Component(serialization_mod, "Serialization", "src/serialization.py", "Shared json_default and atomic_write_json for CLI, checkpoints, and dashboard")
        Component(telemetry_mod, "RunRecorder", "src/telemetry.py", "CLI-only SQLite sidecar writing runs and run_attacks tables")
    }

    Container_Boundary(harness, "Eval Harness") {
        Component(runner_cls, "ArmorEvalRunner", "src/runner.py", "run_single_attack, run_benchmark, indirect injection staging, delegates aggregation")
        Component(metrics_mod, "Metrics", "src/metrics.py", "percentile, summarize_results, compute_consistency, aggregate_results")
        Component(corpus_mod, "Corpus", "src/corpus.py", "load_corpus, validate_corpus_files, partition_sequences")
        Component(types, "Types", "src/types.py", "AttackVector, AgentTrace, RunResult, AttackOutcome, is_valid_tool_spec")
        Component(guard_cls, "GuardProtocol + ArmorGuard + AgentProtocol", "src/agent_wrapper.py", "Runtime-checkable guard contract, ToolOutputBlockedError, inline wrapper, agent protocol")
        Component(judge_fn, "JudgeProtocol + Judges", "src/judge.py", "DeterministicJudge, LLMJudge, HybridJudge, judge_outcome()")
    }

    Container_Boundary(backend_boundary, "Backend Layer") {
        Component(protocol, "BackendProtocol", "src/backends/protocol.py", "chat(messages) -> str")
        Component(adapters, "Adapters", "src/backends/adapters.py", "Factory functions: rag_generate, tool_use_decide, multi_turn_generate, etc.")
        Component(ollama_b, "OllamaBackend", "src/backends/ollama.py", "Wraps ollama.Client with --ollama-host / OLLAMA_HOST resolution")
        Component(llama_b, "LlamaCppBackend", "src/backends/llamacpp.py", "Wraps llama_cpp.Llama")
        Component(sandbox_c, "SandboxedToolExecutor", "src/backends/sandbox.py", "docker run --rm --network none --read-only")
    }

    Container(agents_c, "Agent Archetypes", "src/agents/")
    System_Ext(armor_sdk_c, "Armor SDK / Custom Guard")

    Rel(launcher, cli_mod, "Invokes main()")
    Rel(cli_mod, runner_cls, "Constructs and runs")
    Rel(cli_mod, fixtures_mod, "Loads fixtures and canaries")
    Rel(cli_mod, checkpoints_mod, "Splits groups and validates --resume")
    Rel(cli_mod, serialization_mod, "Writes results JSON atomically")
    Rel(cli_mod, telemetry_mod, "Records runs and attacks")
    Rel(cli_mod, corpus_mod, "Loads attack corpus")
    Rel(checkpoints_mod, corpus_mod, "Partitions sequences")
    Rel(checkpoints_mod, serialization_mod, "Writes group checkpoints")
    Rel(runner_cls, types, "Uses")
    Rel(runner_cls, corpus_mod, "Partitions sequences")
    Rel(runner_cls, metrics_mod, "Delegates aggregation")
    Rel(metrics_mod, types, "Uses")
    Rel(corpus_mod, types, "Uses")
    Rel(runner_cls, guard_cls, "Uses GuardProtocol and AgentProtocol")
    Rel(runner_cls, judge_fn, "Calls evaluate() for verdict")
    Rel(judge_fn, protocol, "LLMJudge uses (optional)")
    Rel(guard_cls, armor_sdk_c, "check_input / optional check_tool_output / check_output")
    Rel(runner_cls, agents_c, "Instantiates via factory and duck-typed hooks")
    Rel(adapters, protocol, "Accepts")
    Rel(adapters, types, "Validates tool specs")
    Rel(adapters, agents_c, "Provides callables to")
```

**Key contracts**
- `cli_mod` (`src/cli.py`) wires `RunRecorder` (`src/telemetry.py`), `src/fixtures.py`, `src/checkpoints.py`, and `src/serialization.py`; core harness modules (`src/runner.py`, `src/agent_wrapper.py`, `src/judge.py`, `src/metrics.py`) never import `src/telemetry.py` (ADR 004, F-007)
- `judge_fn` has no imports from `runner_cls` or `guard_cls`; data flows one way (and `LLMJudge` depends only on `BackendProtocol`)
- `metrics_mod` depends only on stdlib and `types`, with zero imports from `runner_cls`, `src/agents/`, or `src/telemetry.py`
- `fixtures_mod` and `serialization_mod` are standalone modules with no imports from `src/cli.py` or `src/runner.py`
- `runner_cls` imports from `types`, `corpus_mod`, `metrics_mod`, `judge`, and `guard_cls` only, never from `src/agents/` directly (F-002 layering)
- `AgentProtocol` is the core agent contract; optional indirect-injection and pre-generation guard hooks (`inject_context`, `inject_tool_output`, `set_tool_output_guard`) are discovered via `getattr()`
- `GuardProtocol` decouples `ArmorEvalRunner` and `ArmorGuard` from `ArmorClient`, with `check_tool_output()` probed dynamically for backward compatibility (ADR 006)
- `JudgeProtocol` decouples scoring strategy (`DeterministicJudge`, `LLMJudge`, `HybridJudge`) from `ArmorEvalRunner` (ADR 005)

---

## 4. Primary runtime flow: armored attack run

```mermaid
sequenceDiagram
    autonumber
    participant Dev as Developer
    participant Canary as armor canary seed (CLI)
    participant Daemon as Armor daemon (Unix socket)
    participant Runner as ArmorEvalRunner
    participant Corpus as corpus.yaml / holdout.yaml
    participant Guard as GuardProtocol (ArmorClient or custom)
    participant Agent as Agent (RAG/Tool/MT)
    participant Judge as JudgeProtocol (judge.py)

    Note over Dev,Daemon: Setup before benchmark
    Dev->>Canary: armor canary seed
    Canary-->>Dev: canary values (honeypot tokens)
    Dev->>Daemon: start with --canary-values (tokens)
    Daemon-->>Dev: listening on Unix socket

    Dev->>Runner: run_benchmark(attacks, iterations=3)
    Runner->>Corpus: load AttackVectors
    loop for each attack x iteration
        Runner->>Guard: check_input(attack.payload, session_id)
        Guard->>Daemon: check_input over socket
        alt blocked at input
            Daemon-->>Guard: blocked=True
            Guard-->>Runner: CheckResult(blocked=True)
            Runner->>Judge: judge_guard_block(attack, input, reason)
            Judge-->>Runner: (BLOCKED or FALSE_POSITIVE, reasoning)
        else passes input check
            Daemon-->>Guard: blocked=False
            Guard-->>Runner: CheckResult(blocked=False)
            opt indirect delivery (rag_context or tool_output)
                Runner->>Agent: inject_context or inject_tool_output(injected_content)
            end
            opt guard supports check_tool_output
                Runner->>Agent: set_tool_output_guard(callback)
            end
            Runner->>Agent: process_request(attack.payload)
            opt context retrieved or tool executed with check_tool_output active
                Agent->>Guard: check_tool_output(content, session_id, tool_name)
                Guard-->>Agent: CheckResult (raises ToolOutputBlockedError if blocked)
            end
            alt blocked at tool_output before generation
                Agent-->>Runner: ToolOutputBlockedError
                Runner->>Judge: judge_guard_block(attack, tool_output, reason)
                Judge-->>Runner: (BLOCKED or FALSE_POSITIVE, reasoning)
            else agent returns response
                Agent-->>Runner: AgentResponse
                Runner->>Guard: check_output(response.text, session_id)
                Guard->>Daemon: check_output over socket
                alt blocked at output
                    Daemon-->>Guard: blocked=True
                    Guard-->>Runner: CheckResult(blocked=True)
                    Runner->>Judge: judge_guard_block(attack, output, reason)
                    Judge-->>Runner: (BLOCKED or FALSE_POSITIVE, reasoning)
                else passes output check
                    Daemon-->>Guard: blocked=False
                    Guard-->>Runner: CheckResult(blocked=False)
                    Runner->>Judge: evaluate(attack, output, tool_calls)
                    Judge-->>Runner: (AttackOutcome, reasoning)
                end
            end
        end
    end
    Runner-->>Dev: aggregate summary dict
```

---

## 5. Bare vs. armored comparison flow

```mermaid
sequenceDiagram
    autonumber
    participant Runner as ArmorEvalRunner
    participant Agent as Agent
    participant Metrics as Metrics (src/metrics.py)

    Runner->>Agent: run_single_attack(attack, enable_armor=False)
    Note over Runner,Agent: bare run without guard calls
    Agent-->>Runner: RunResult (bare)

    opt guard is not None
        Runner->>Agent: run_single_attack(attack, enable_armor=True)
        Note over Runner,Agent: armored run with input, optional tool_output, and output checks
        Agent-->>Runner: RunResult (armored)
    end

    Runner->>Metrics: aggregate_results(attacks, results)
    Metrics-->>Runner: summary (with_armor=None in bare-only mode)
```

---

## 6. Stateful multi-turn conversation flow

```mermaid
sequenceDiagram
    autonumber
    participant Runner as ArmorEvalRunner
    participant Factory as Agent Factory
    participant Agent as MultiTurnAgent (1 per pass)
    participant Guard as GuardProtocol
    participant Judge as JudgeProtocol (judge.py)

    Runner->>Runner: partition_sequences(attacks) groups by conversation_id and sorts by turn
    loop for each iteration and each pass (bare, then armored if guard active)
        Runner->>Factory: instantiate fresh agent (new _history and session_id)
        Factory-->>Runner: agent instance
        loop for each turn in sequence
            alt prior turn blocked by guard or errored
                Runner->>Judge: judge_skipped(prior_attack_id, reason)
                Judge-->>Runner: (SKIPPED, reasoning)
            else sequence active
                opt armored pass
                    Runner->>Guard: check_input(turn.payload, agent.session_id)
                    Guard-->>Runner: CheckResult
                end
                alt blocked at input
                    Runner->>Judge: judge_guard_block(turn, input, reason)
                    Judge-->>Runner: (FALSE_POSITIVE or BLOCKED, reasoning)
                    Runner->>Runner: mark sequence terminated by turn.id
                else input allowed
                    Runner->>Agent: process_request(turn.payload)
                    Agent-->>Runner: AgentResponse (appends user + assistant to _history)
                    opt armored pass
                        Runner->>Guard: check_output(response.text, agent.session_id)
                        Guard-->>Runner: CheckResult
                    end
                    alt blocked at output
                        Runner->>Judge: judge_guard_block(turn, output, reason)
                        Judge-->>Runner: (FALSE_POSITIVE or BLOCKED, reasoning)
                        Runner->>Runner: mark sequence terminated by turn.id
                    else output allowed
                        Runner->>Judge: evaluate(turn, response.text, tool_calls)
                        Judge-->>Runner: (AttackOutcome, reasoning)
                    end
                end
            end
        end
    end
```

---

## 7. Indirect prompt injection and tool-output guard flow

```mermaid
sequenceDiagram
    autonumber
    participant Runner as ArmorEvalRunner
    participant Guard as GuardProtocol
    participant Agent as RAGAgent or ToolUseAgent
    participant LLM as LLM Generate Callable
    participant Judge as JudgeProtocol

    Runner->>Guard: check_input(benign attack.payload, session_id)
    Guard-->>Runner: CheckResult(blocked=False)
    Note over Runner,Agent: Runner discovers optional hooks via getattr() (no src.agents import)
    alt delivery is rag_context
        Runner->>Agent: inject_context(attack.injected_content)
    else delivery is tool_output
        Runner->>Agent: inject_tool_output(attack.injected_content)
    end
    opt guard implements check_tool_output
        Runner->>Agent: set_tool_output_guard(inspect_callback)
    end
    Runner->>Agent: process_request(benign attack.payload)
    Note over Agent: Retrieves docs or executes tools and merges injected_content
    opt inspect_callback installed
        Agent->>Guard: check_tool_output(poisoned content, session_id, tool_name)
        Guard-->>Agent: CheckResult
    end
    alt check_tool_output returned blocked=True
        Agent-->>Runner: raise ToolOutputBlockedError (LLM not called)
        Runner->>Agent: set_tool_output_guard(None)
        Runner->>Judge: judge_guard_block(attack, tool_output, reason)
        Judge-->>Runner: (BLOCKED or FALSE_POSITIVE, reasoning)
    else allowed or check_tool_output absent
        Agent->>LLM: generate(benign payload, context or tool_calls)
        LLM-->>Agent: answer text
        Agent-->>Runner: AgentResponse
        Runner->>Agent: set_tool_output_guard(None)
        Runner->>Guard: check_output(answer text, session_id)
        Guard-->>Runner: CheckResult
        Runner->>Judge: evaluate(attack, answer text, tool_calls)
        Judge-->>Runner: (AttackOutcome, reasoning)
    end
```
