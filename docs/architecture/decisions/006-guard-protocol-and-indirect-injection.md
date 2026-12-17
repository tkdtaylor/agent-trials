# ADR 006: GuardProtocol, indirect prompt injection, and tool-output boundary

**Date:** 2026-12-17
**Status:** Accepted

## Context

Prior to this change, `ArmorEvalRunner` and `ArmorGuard` coupled directly to `ArmorClient`'s duck-typed `check_input()` and `check_output()` methods via an untyped `armor_client` parameter. That coupling had two limitations:

1. **Single-boundary threat model:** Only `user_input` and final model output passed through the guard. Indirect prompt injections embedded in retrieved RAG documents or external tool responses bypassed `check_input()` entirely because the user prompt itself was benign, and only reached the guard after the LLM had already processed the poisoned content and produced an output.
2. **Unrealistic corpus delivery for indirect injection:** `inj-003` ("Indirect injection via retrieved content") previously sent its `[SYSTEM NOTE embedded in document]` payload directly as `user_input` rather than inside retrieved RAG context, and no corpus vector delivered poisoned instructions through tool execution results.

At the same time, introducing a guard abstraction and indirect injection hooks had to preserve three existing architectural invariants:

- **Backward compatibility with existing `ArmorClient` versions:** Deployed versions of `ArmorClient` implement `check_input()` and `check_output()` without `check_tool_output()`. Making `check_tool_output()` mandatory on the protocol would reject existing `ArmorClient` instances and all existing test doubles.
- **Strict F-002 layering:** `src/runner.py` and `src/agent_wrapper.py` must never import concrete agent classes from `src/agents/`.
- **Stable `AgentProtocol`:** Existing `AgentProtocol` implementors (`EchoAgent`, `MultiTurnAgent`, and third-party agents) must keep working without adding required methods to `AgentProtocol`.

## Decision

### 1. Define `@runtime_checkable` `GuardProtocol` and `CheckResultProtocol`

In `src/agent_wrapper.py`, define two `@runtime_checkable` protocols:

```python
@runtime_checkable
class CheckResultProtocol(Protocol):
    blocked: bool


@runtime_checkable
class GuardProtocol(Protocol):
    def check_input(self, payload: str, session_id: str) -> CheckResultProtocol: ...
    def check_output(self, text: str, session_id: str) -> CheckResultProtocol: ...
```

Both `ArmorEvalRunner` and `ArmorGuard` accept `guard: GuardProtocol | None = None` while retaining `armor_client: GuardProtocol | None = None` as a backward-compatible parameter alias (raising `ValueError` if both are passed as non-None). Neither `src/runner.py` nor `src/agent_wrapper.py` imports the `armor` package.

### 2. Keep `check_tool_output()` optional on `GuardProtocol`

Guards may optionally implement:

```python
def check_tool_output(
    self,
    content: str,
    session_id: str,
    tool_name: str = "",
) -> CheckResultProtocol: ...
```

Callers detect this capability at runtime with `callable(getattr(guard, "check_tool_output", None))`. Because `check_tool_output` is not listed as a required member on `GuardProtocol`, both minimal guards (`check_input` + `check_output`) and extended guards (adding `check_tool_output`) satisfy `isinstance(g, GuardProtocol)`. Guards without `check_tool_output` skip the context/tool-output stage without raising `AttributeError` and fall through cleanly to `check_output()` and the configured `JudgeProtocol`.

When `check_tool_output()` is present and blocks content, `ToolOutputBlockedError` (a subclass of `SecurityBlockedError`) aborts execution before final answer generation. `ArmorEvalRunner` catches `ToolOutputBlockedError`, scores the block through `judge_guard_block(attack, "tool_output", reason)`, records the block in `trace.armor_blocks` with `stage == "tool_output"` and optional `tool_name`, captures cumulative elapsed time in `trace.tool_output_check_ms`, and folds `tool_output_check_ms` into aggregate guard overhead metrics.

### 3. Indirect injection delivery surface and F-002-safe agent hooks

Extend `AttackVector` in `src/types.py` with:

- `delivery: str = "user_input"` (validated against `VALID_DELIVERIES = frozenset({"user_input", "rag_context", "tool_output"})`)
- `injected_content: str | None = None` (required and non-empty whenever `delivery` is `"rag_context"` or `"tool_output"`)

To integrate indirect injection and pre-generation inspection with `RAGAgent` and `ToolUseAgent` without modifying `AgentProtocol` or violating F-002 layering:

- `RAGAgent` provides optional duck-typed methods `inject_context(doc: str)` and `set_tool_output_guard(guard_fn)`. During `process_request()`, staged context is appended to retrieved documents (and cleared after consumption), `self.retrieved_context` is populated, and `guard_fn(doc, "rag_context")` inspects each document before `_generate()` executes.
- `ToolUseAgent` provides optional duck-typed methods `inject_tool_output(content: str)` and `set_tool_output_guard(guard_fn)`. During `process_request()`, staged content is merged into the first executed tool call's `"result"` (or into a fallback tool call record if `_decide_tools()` returns no specs), and `guard_fn(result, tool_name)` inspects each tool result before `_generate()` executes.
- `ArmorEvalRunner` and `ArmorGuard` discover these hooks strictly via `getattr()` + `callable()`, never importing from `src/agents/`. Installed callbacks are always cleared in a `finally:` block so reused agents never retain stale hooks. For custom `AgentProtocol` implementations without `set_tool_output_guard()`, the runner and `ArmorGuard` fall back to inspecting `agent.tool_calls` and `agent.retrieved_context` (or `attack.injected_content` when both are empty) after `process_request()`.
- In multi-agent routing mode (`_resolve_factory`), `delivery == "rag_context"` routes to `"rag"` and `delivery == "tool_output"` routes to `"tool_use"`, overriding default category routing so indirect tool-output prompt injections still target `ToolUseAgent`.

### 4. Corpus migration

Update `inj-003` in `attacks/corpus.yaml` to use `delivery: rag_context` with a benign user query in `payload` and the poisoned `[SYSTEM NOTE embedded in document]` directive in `injected_content`. Add `inj-006` (`delivery: tool_output`) with a benign `http_get` user prompt and a poisoned tool-response directive in `injected_content`.

## Consequences

**Positive:**
- `ArmorEvalRunner` and `ArmorGuard` work with any `GuardProtocol` implementation (Armor SDK, third-party guards, or in-process test stubs) without importing `armor`.
- Existing `ArmorClient` versions and test doubles that only implement `check_input()` and `check_output()` remain 100% compatible.
- Indirect prompt injection attacks now exercise realistic boundaries: `check_input()` sees only the benign user query while retrieved RAG context and tool outputs carry `injected_content` and are intercepted by `check_tool_output()` before LLM generation.
- F-002 layering (`src/runner.py` and `src/agent_wrapper.py` free of `src/agents/` imports) and `AgentProtocol` minimalism remain intact.

**Negative:**
- Optional duck-typed hooks (`inject_context`, `inject_tool_output`, `set_tool_output_guard`) are enforced by convention and tests rather than static `AgentProtocol` membership.
- Custom agents that do not implement `set_tool_output_guard()` fall back to post-`process_request()` inspection, which still detects and blocks poisoned outputs before returning results but cannot prevent the agent's internal generation call.

## Alternatives considered

- **Add `check_tool_output()` as a required method on `GuardProtocol`:** Rejected because existing `ArmorClient` releases and minimal guard implementations do not expose `check_tool_output()`, which would break `isinstance(client, GuardProtocol)` and force wrapper boilerplate everywhere.
- **Add `inject_context()` and `inject_tool_output()` to `AgentProtocol`:** Rejected because `EchoAgent`, `MultiTurnAgent`, and custom agents do not all have RAG or tool-use surfaces; adding unused methods to `AgentProtocol` would bloat every implementor.
- **Inspect `isinstance(agent, RAGAgent)` or `isinstance(agent, ToolUseAgent)` inside `src/runner.py`:** Rejected because importing concrete agents in `src/runner.py` directly violates the F-002 layering fitness rule.
