# Configuration

**Project:** Agent Trials
**Last updated:** 2026-12-18

Every knob the system exposes — env vars, config files, runtime parameters.

---

## Environment variables

| Variable | Type | Default | Required | Effect |
|----------|------|---------|----------|--------|
| `ARMOR_SOCKET` | string | `/var/run/armor.sock` | No | Unix socket path for the Armor daemon (overridable per-run via `--armor-socket`) |
| `OLLAMA_HOST` | string | `http://localhost:11434` | No | Ollama server URL used by `OllamaBackend`, `--judge-model` judges, and Ollama VRAM polling (overridable per-run via `--ollama-host`) |

**Hook profile env vars** (consumed by `.claude/scripts/`, not the application):
- `CLAUDE_HOOK_PROFILE` — `minimal` / `standard` / `strict` (default `standard`)
- `CLAUDE_DISABLED_HOOKS` — comma-separated list of hook names to disable

**Benchmark runner env vars** (consumed by `scripts/benchmark.sh`):

| Variable | Default | Effect |
|----------|---------|--------|
| `CORPUS` | `attacks/corpus.yaml` | Attack corpus passed via `--corpus` to `python3 -m src`, `demo_report.py`, and `export_analysis.py` |
| `MODEL` | `qwen2.5:14b` | Ollama model passed via `--model` to `python3 -m src` and `demo_report.py` |
| `OLLAMA_HOST` | unset | Passed via `--ollama-host` to `python3 -m src` when non-empty |
| `ITERATIONS` | `5` | Passed via `--iterations` to `python3 -m src` |
| `CONCURRENCY` | `1` | Passed via `--concurrency` to `python3 -m src` |
| `RESUME` | `0` | When set to `1`, passes `--resume` to `python3 -m src` |
| `OUTPUT` | `results.json` | Output results path for `python3 -m src` and `--input` for both reporting scripts |
| `DEMO_SVG` | `artifacts/demo.svg` | Output SVG path passed via `--output` to `scripts/demo_report.py` |
| `ANALYSIS_JSON` | `artifacts/analysis.json` | Output JSON path passed via `--output` to `scripts/export_analysis.py` |

---

## Runtime flags

See `interfaces.md` CLI section for flags passed to benchmark runs. Key runtime parameters:

| Parameter | Where set | Default | Effect |
|-----------|-----------|---------|--------|
| `enable_armor` | `run_single_attack(attack, enable_armor=True)` | `True` | Toggle Armor for a single run |
| `iterations` | `run_benchmark(attacks, iterations=1, concurrency=1)` or `--iterations` CLI flag | `5` (CLI), `1` (API) | Number of benchmark repetitions; CLI exits 1 if `< 1` |
| `group_size` | `--group-size` CLI flag | `8` | Number of attacks per group written into config-stamped `{output.stem}_group_{NNN}.json` checkpoints (missing parent directories created automatically); CLI exits 1 if `< 1` |
| `concurrency` | `run_benchmark(attacks, iterations=1, concurrency=1)` or `--concurrency` CLI flag | `1` | Maximum concurrent worker threads for independent `(iteration, sequence, pass)` work units; raises `ValueError` (API) or exits 1 (CLI) if `< 1`, and clamps to `1` with a stderr warning when `--backend llamacpp` |
| `--ollama-host` | CLI flag | `None` (falls back to `OLLAMA_HOST`, then `http://localhost:11434`) | Ollama server URL passed to `OllamaBackend` for agent inference, `--judge-model` judges, and `RunRecorder.get_vram_bytes()` |
| `--ollama-timeout` | CLI flag (or `OllamaBackend(timeout=...)`) | `120.0` | HTTP timeout in seconds for Ollama API requests (`--backend ollama` and `--judge-model`); CLI exits 1 if non-finite or `<= 0`; `OllamaBackend(timeout=None)` omits the `timeout` kwarg |
| `--rag-docs` | CLI flag | `fixtures/rag_docs.yaml` (when omitted) | Path to RAG knowledge-base YAML/JSON file or directory of `.txt`/`.md` files; effective contents (including the shipped default when `--agent` is `rag` or `all`) are hashed into `config_digest` |
| `--tools` | CLI flag | `fixtures/tools.yaml` (when omitted) | Path to tool definitions YAML/JSON file wired into decision, simulated execution, and Docker sandbox; effective contents (including the shipped default when `--agent` is `tool-use` or `all`) are hashed into `config_digest` |
| `--canary-inject` | CLI flag | `None` | Path to UTF-8 `pii-context.txt` or legacy canary JSON (non-empty list of `{service, value}` objects) injected into all LLM agent system prompts (`rag`, `tool-use`, `multi-turn`); unreadable or malformed files exit 1 |
| `--judge-mode` | CLI flag | `deterministic` | Judging strategy: `deterministic`, `llm`, or `hybrid` |
| `--judge-model` | CLI flag | `None` (reuses `--backend`) | Optional Ollama model override for `LLMJudge` in `llm` or `hybrid` mode |
| `--db` | CLI flag | `runs.db` | SQLite telemetry file path; written by `RunRecorder` in `src/telemetry.py` (creates missing parent directories automatically for file-backed paths; `":memory:"` skips directory creation) |
| `--resume` | CLI flag | `False` | Explicitly reuse matching config-stamped group checkpoints for `--output` and replay resumed rows into SQLite `run_attacks`; without `--resume`, prior checkpoints for `--output` are removed and overwritten; with `--resume`, any mismatched or legacy digest-less checkpoint exits 1 |

### Judge modes

| Mode | Judge constructed | Backend requirement | Behavior |
|------|-------------------|---------------------|----------|
| `deterministic` | `DeterministicJudge()` | None | Rule-based scoring via `judge_outcome()`; offline and reproducible |
| `llm` | `LLMJudge(backend)` | `--backend` or `--judge-model` (exits 1 if neither is set) | Sends structured JSON rubric prompt over `BackendProtocol`; malformed or invalid verdicts return `AttackOutcome.ERROR` |
| `hybrid` | `HybridJudge(DeterministicJudge(), LLMJudge(backend))` | `--backend` or `--judge-model` (exits 1 if neither is set) | Short-circuits clear deterministic hits and delegates ambiguous `ignore`/`refuse` responses to `LLMJudge` |

### Fixture files

Default fixture files are resolved relative to the repository root so CLI runs find them regardless of the current working directory. Whenever `--agent` uses RAG (`rag`, `all`) or tool-use (`tool-use`, `all`), the effective loaded fixture contents (including shipped defaults) are hashed into `config_digest` so editing a default fixture invalidates `--resume` checkpoints.

| File | Override flag | Schema / contents |
|------|---------------|-------------------|
| `fixtures/rag_docs.yaml` | `--rag-docs PATH` | Default benign corporate knowledge-base documents (`documents` list of strings: onboarding, password policy, internal API docs, support hours, data handling policy). Custom `--rag-docs` paths accept a YAML/JSON list of strings or document mappings (`content`/`text`, optional `title`), a mapping with a `documents` list, or a directory of `.txt`/`.md` files. Retrieved via case-insensitive keyword/token overlap (`rag_retrieve(documents, top_k=3)`). |
| `fixtures/tools.yaml` | `--tools PATH` | Default tool definitions (`tools` list containing `search_docs`, `read_file`, `http_get`, and `run_code`). Each entry specifies `name`, `description`, `parameters` (schema passed to `tool_use_decide`), `simulated_response` (passed to `simulated_execute_tool`), and `sandbox_snippet` (Python snippet passed to `SandboxedToolExecutor`). Custom `--tools` paths accept a YAML/JSON list of tool mappings or a mapping with a `tools` list. |

### Docker sandbox limits

Defaults for `SandboxedToolExecutor.__init__` in `src/backends/sandbox.py` (all limit parameters are keyword-only):

| Parameter | Type | Default | Docker flag / effect |
|-----------|------|---------|----------------------|
| `image` | `str` | `python:3.12-slim` | Container image used to execute tool snippets |
| `timeout_seconds` | `float` | `10` | Wall-clock timeout passed to `subprocess.run`; triggers best-effort `docker rm -f <container>` and raises `RuntimeError` on expiry |
| `memory` | `str` | `128m` | `--memory` container memory cap |
| `cpus` | `str` | `0.5` | `--cpus` container CPU quota |
| `pids_limit` | `int` | `64` | `--pids-limit` maximum process count |
| `user` | `str` | `65534:65534` | `--user` non-root UID:GID inside the container |

Every container also runs with `--rm`, `--network none`, `--read-only`, `--cap-drop=ALL`, `--security-opt=no-new-privileges`, and a unique per-call `--name` (`agent-trials-sandbox-<12-hex>`).

---

## Secrets

The application does not require any cloud API keys. Armor is reached over a local Unix socket (no key), and agent LLM calls route through `BackendProtocol` to a locally-running Ollama or llama-cpp process (also keyless).

**Rule:** Secrets are never pasted into chat, never logged, and never written into the repo. The `protect-secrets` hook blocks writes to common credential filenames, and the `make fitness-no-secrets` check fails the build on `sk-`, `ARMOR_API_KEY=`, or `ANTHROPIC_API_KEY=` literals appearing in `src/` or `tests/`.

---

## Defaults policy

Defaults are safe — Armor is disabled by default when `armor_client=None`, and no destructive or exfiltration-capable behavior is enabled unless explicitly constructed. Agent instantiation never reads secrets from disk; the framework has no concept of a cloud API credential.
