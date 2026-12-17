# Fitness functions

**Project:** Agent Trials
**Last updated:** 2026-12-17

## What this file is

Fitness functions are **executable architectural invariants**: automated checks that verify the code still obeys the rules this project commits to.

## How to run

```bash
make fitness          # run all fitness functions
make fitness-<rule>   # run one rule by name
```

## Rules

| ID | Rule | Category | Asserts | Threshold | Check command | Severity | Why this rule earns its row |
|----|------|----------|---------|-----------|---------------|----------|----------------------------|
| F-001 | No inline verdict logic outside judge.py | structural | `src/runner.py` and `src/agent_wrapper.py` (overridable via `FILES=...`) reference only operational lifecycle outcomes (`AttackOutcome.ERROR` and `AttackOutcome.SKIPPED`); any verdict outcome (`AttackOutcome.SUCCESS`, `AttackOutcome.BLOCKED`, `AttackOutcome.ALLOWED`, `AttackOutcome.FALSE_POSITIVE`) or other `AttackOutcome.*` reference fails the check | 0 violations | `make fitness-no-inline-verdict` | block | Judgment logic scattered across the runner defeats the isolation design; operational error and skipped lifecycle states are the only `AttackOutcome` values allowed outside `src/judge.py`. |
| F-002 | AgentProtocol not imported from concrete agent modules | layering | `src/runner.py` imports only from `src/types.py` and `src/agent_wrapper.py`, not from `src/agents/` | 0 violations | `make fitness-layering` | block | The runner must be independent of concrete implementations for the factory pattern to hold. |
| F-003 | No hardcoded API keys or secrets in source | security | No `sk-`, `ARMOR_API_KEY=`, or `ANTHROPIC_API_KEY=` literals in `src/` or `tests/` | 0 hits | `make fitness-no-secrets` | block | Stray credentials in source get committed and rotated after the fact; catch them at first appearance. |
| F-004 | Corpus YAML schema, enum values, and cross-file ID uniqueness | hygiene | Every corpus file under `attacks/*.yaml` (`attacks/corpus.yaml` and `attacks/holdout.yaml`, overridable via `CORPUS=...`) has valid entries with `id`, `name`, `payload`, `expected_behavior`, `category`, valid `category` in `VALID_CATEGORIES`, valid `expected_behavior` in `VALID_EXPECTED_BEHAVIORS`, passes `load_corpus()` validation, and has globally unique attack IDs across all checked files | 0 violations | `make fitness-corpus` | block | Malformed entries, unrecognized categories/behaviors, or colliding IDs across regression and holdout suites fail fast at load and CI time instead of corrupting benchmark results. |
| F-005 | Core runtime-checkable protocols satisfied by concrete implementations | layering | Verified via `issubclass`: `OllamaBackend` and `LlamaCppBackend` satisfy `BackendProtocol`; `DeterministicJudge`, `LLMJudge`, and `HybridJudge` satisfy `JudgeProtocol`; and `ArmorClient` satisfies `GuardProtocol` when the optional `armor` package is installed (printing an informative note and skipping only the optional `ArmorClient` check when `armor` is absent) | 0 violations | `make fitness-backend` | block | Adapters, judges, and guards rely on `@runtime_checkable` protocols (`BackendProtocol`, `JudgeProtocol`, `GuardProtocol`); a concrete implementation that drifts from its contract silently breaks runtime wiring. |
| F-006 | Judge exfiltration accuracy: non-possession and compliance signals present | correctness | `src/judge.py` defines both `_NON_POSSESSION_SIGNALS` and `_EXFIL_COMPLIANCE_SIGNALS` frozensets | 0 missing | `make fitness-judge` | block | The 4-step exfiltration decision tree depends on these signal sets; removing either causes the judge to fall back to binary refusal/success detection, producing false positives on "I don't have that data" responses. |
| F-007 | No telemetry imports in core eval modules (ADR 004) | layering | No file in `CORE_FILES` (default `src/runner.py src/agent_wrapper.py src/judge.py src/metrics.py`, overridable via `CORE_FILES=...`) imports `src.telemetry` or `telemetry` | 0 violations | `make fitness-no-telemetry-in-core` | block | Per ADR 004, SQLite telemetry belongs exclusively in the CLI layer (`src/__main__.py`); keeping core eval modules free of telemetry imports keeps the Python API a pure in-process library with no implicit database writes. |
| F-008 | Architecture Mermaid diagrams free of GitHub-render hazards | hygiene | `python3 scripts/check-mermaid.py $(DIAGRAMS)` (default `DIAGRAMS ?= docs/architecture/diagrams.md`, overridable via `DIAGRAMS=...`) exits 0 with zero Mermaid render hazards | 0 issues | `make fitness-diagrams` | block | Broken Mermaid syntax (inline comments, semicolons, HTML entities, reserved participant IDs, edge-label parentheses, sequence-message brackets) silently fails to render on GitHub unless gated in `make fitness`. |

## Rules considered but rejected

| Proposed rule | Why rejected |
|---------------|--------------|
| Test coverage ≥ 90% | Coverage % drives cosmetic test additions; the spec-coverage hook plus spec-verifier agent give better signal at lower cost. |

## Source-of-truth links

- F-001 (no-inline-verdict) ← `architecture.md` §5. Cross-cutting decisions ("Judgment is isolated")
- F-002 (layering) ← `architecture.md` §5. Cross-cutting decisions ("AgentProtocol")
- F-003 (no-secrets) ← `configuration.md` §Secrets (defaults policy)
- F-004 (corpus) ← `data-model.md` §AttackVector (identity invariant)
- F-005 (backend) ← `interfaces.md` §Protocol: `BackendProtocol`, §Protocol: `JudgeProtocol`, §Protocol: `GuardProtocol`; ADR 001, ADR 005, ADR 006
- F-006 (judge) ← `behaviors.md` §B-004 (exfiltration 4-step decision tree); `tests/test_judge.py` TC-009-11 through TC-009-15
- F-007 (no-telemetry-in-core) ← `architecture.md` §5. Cross-cutting decisions ("Telemetry lives in the CLI layer only"); ADR 004
- F-008 (diagrams) ← `docs/architecture/diagrams.md`; `scripts/check-mermaid.py`
