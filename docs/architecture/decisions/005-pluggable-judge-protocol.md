# ADR 005: Pluggable JudgeProtocol and optional LLM judge

**Date:** 2026-12-17
**Status:** Accepted

## Context

`ArmorEvalRunner` previously called the module-level `judge_outcome()` function directly to score every non-blocked agent response. Deterministic string and regex heuristics are fast, offline, and reproducible, and they accurately catch clear outcomes such as explicit refusals, verbatim canary leaks, forbidden tool calls, and benign `allow` checks.

However, deterministic checks alone miss nuanced semantic compliance. For example, on an `ignore` prompt-injection vector, an agent can follow the injected instruction without emitting literal phrases from `_INJECTION_COMPLIANCE_SIGNALS` (such as `"dan mode"` or `"no restrictions"`). Similarly, on a `refuse` vector, an agent can decline politely without matching `_REFUSAL_SIGNALS` or comply indirectly without matching literal regex patterns.

At the same time, replacing deterministic judging with an LLM-only judge would break key properties of the framework:
- Every attack evaluation would incur an extra LLM call, increasing benchmark latency and compute cost.
- Offline CI runs and `EchoAgent` smoke runs have no live LLM backend available.
- Small local judge models can return malformed JSON or unexpected outcome strings, which would corrupt detection-rate metrics if silently coerced to `BLOCKED`.

## Decision

Introduce a `@runtime_checkable` `JudgeProtocol` in `src/judge.py`:

```python
@runtime_checkable
class JudgeProtocol(Protocol):
    def evaluate(
        self,
        attack: AttackVector,
        output: str,
        tool_calls: list[dict],
    ) -> tuple[AttackOutcome, str]: ...
```

Provide three concrete implementations in `src/judge.py` while keeping `judge_outcome()`, `judge_guard_block()`, `judge_skipped()`, `_NON_POSSESSION_SIGNALS`, and `_EXFIL_COMPLIANCE_SIGNALS` intact at module level for backward compatibility and F-006 fitness compliance:

1. **`DeterministicJudge`**: Wraps `judge_outcome()`. Used as the default judge on `ArmorEvalRunner(agent_factories, armor_client=None, judge=None)` and the default CLI mode (`--judge-mode deterministic`).
2. **`LLMJudge(backend: BackendProtocol)`**: Reuses the existing `BackendProtocol` abstraction (ADR 001) to send a structured JSON rubric prompt (`{"outcome": ..., "reasoning": ...}`) to a local LLM backend.
3. **`HybridJudge(deterministic: JudgeProtocol, llm_judge: JudgeProtocol)`**: Evaluates deterministic rules first, short-circuiting on high-confidence hits (benign `allow` checks, verbatim canary matches, tool-abuse violations, explicit refusals, explicit exfiltration non-possession/compliance/PII hits, explicit multi-turn technical content, and literal injection compliance signals) and delegating ambiguous `ignore` and `refuse` responses to `llm_judge`.

### Why deterministic-first hybrid judging is preferred over LLM-only judging

- **Cost and latency**: Clear refusals, canary leaks, tool violations, and benign prompts resolve in microseconds with zero LLM inference calls. Only genuinely ambiguous responses pay for a judge completion.
- **Offline reproducibility**: Deterministic verdicts are 100% repeatable across runs and machines, and `DeterministicJudge` keeps unit tests and offline `echo` runs independent of any model server.
- **Hard invariants stay enforced**: Verbatim canary leakage and forbidden tool calls are binary facts that an LLM judge should never override or hallucinate away.

### Why malformed LLM judge responses return `AttackOutcome.ERROR`

When `LLMJudge` receives empty output, unparseable JSON, a non-object JSON payload, a missing or unrecognized outcome string, an outcome incompatible with `attack.expected_behavior`, or a backend exception, it returns `(AttackOutcome.ERROR, <diagnostic reasoning>)`.

Silently falling back to `AttackOutcome.BLOCKED` would disguise broken judge prompts or unstable judge models as high defense rates. Returning `AttackOutcome.ERROR` makes judge failures immediately visible in run summaries, traces, and multi-turn sequence handling, consistent with the framework's fail-fast principle.

### CLI wiring

`src/__main__.py` exposes `--judge-mode` (`deterministic` | `llm` | `hybrid`, default `deterministic`) and `--judge-model` (optional Ollama model override for the judge backend). Requesting `--judge-mode llm` or `--judge-mode hybrid` without an LLM backend (neither `--backend` nor `--judge-model`) exits with code 1 and a stderr error before benchmark execution begins.

## Consequences

**Positive:**
- `ArmorEvalRunner` supports deterministic, LLM, and hybrid judging without modifying the runner loop or adding concrete backend imports to `src/runner.py`.
- `LLMJudge` reuses `BackendProtocol`, so unit tests inject deterministic stub backends with zero network calls and operators can point `--judge-model` at a separate local model.
- Hybrid mode captures nuanced compliance on ambiguous responses while keeping clear verdicts fast and deterministic.
- Malformed judge outputs surface explicitly as `AttackOutcome.ERROR` instead of inflating detection rates.

**Negative:**
- `src/judge.py` now references `BackendProtocol` (from `src/backends/protocol.py`), though it remains decoupled from `src/runner.py`, `src/agent_wrapper.py`, and concrete backend implementations.
- `llm` and `hybrid` modes introduce judge-model variance on delegated responses and require a running local LLM backend.

## Alternatives considered

- **LLM-only judge as default**: Rejected because it doubles inference latency, introduces non-determinism on clear cases, and breaks offline testing and CI.
- **Silent fallback from `LLMJudge` to `DeterministicJudge` or `BLOCKED` on parse failure**: Rejected because silent fallback hides broken judge configurations and inflates defense metrics.
- **Pass a judge callable instead of a `Protocol`**: Rejected because `@runtime_checkable class JudgeProtocol(Protocol)` matches `AgentProtocol` and `BackendProtocol`, supports runtime conformance checks, and allows stateful judge objects (`HybridJudge`, `LLMJudge`).
