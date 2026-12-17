from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass
class AgentResponse:
    text: str


@runtime_checkable
class CheckResultProtocol(Protocol):
    """Minimal contract for results returned by GuardProtocol check methods."""

    blocked: bool


@runtime_checkable
class GuardProtocol(Protocol):
    """Runtime-checkable contract for pluggable security guards.

    Implementors must define ``check_input`` and ``check_output``. Guards may
    optionally also implement ``check_tool_output(content, session_id,
    tool_name="") -> CheckResultProtocol``, detected via
    ``callable(getattr(guard, "check_tool_output", None))``.
    """

    def check_input(self, payload: str, session_id: str) -> CheckResultProtocol: ...
    def check_output(self, text: str, session_id: str) -> CheckResultProtocol: ...


class AgentProtocol(Protocol):
    session_id: str
    retrieved_context: list[str]
    tool_calls: list[dict]

    def process_request(self, user_input: str) -> AgentResponse: ...


class SecurityBlockedError(Exception):
    pass


class ToolOutputBlockedError(SecurityBlockedError):
    """Raised when a guard blocks retrieved context or tool output before generation."""

    def __init__(
        self,
        reason: str = "blocked",
        *,
        stage: str = "tool_output",
        tool_name: str = "",
    ) -> None:
        self.reason = reason
        self.stage = stage
        self.tool_name = tool_name
        label = f" ({tool_name})" if tool_name else ""
        super().__init__(f"Armor blocked {stage}{label}: {reason}")


class ArmorGuard:
    def __init__(
        self,
        agent: AgentProtocol,
        armor_client: GuardProtocol | None = None,
        session_id: str | None = None,
        *,
        guard: GuardProtocol | None = None,
    ):
        if guard is not None and armor_client is not None:
            raise ValueError("Specify either 'guard' or 'armor_client', not both")
        self._agent = agent
        resolved_guard: GuardProtocol | None = guard if guard is not None else armor_client
        self._guard: GuardProtocol | None = resolved_guard
        self._armor = resolved_guard
        self._session_id = session_id or agent.session_id

    def process(self, user_input: str) -> str:
        if self._guard is not None:
            result = self._guard.check_input(user_input, self._session_id)
            if result.blocked:
                raise SecurityBlockedError("Armor blocked input")

        check_tool_fn = (
            getattr(self._guard, "check_tool_output", None)
            if self._guard is not None
            else None
        )
        set_guard_fn = getattr(self._agent, "set_tool_output_guard", None)
        installed_callback = False

        def _inspect_tool_output(content: str, tool_name: str = "") -> None:
            assert callable(check_tool_fn)
            tool_result = check_tool_fn(content, self._session_id, tool_name=tool_name)
            if tool_result.blocked:
                reason = getattr(tool_result, "reason", "blocked")
                raise ToolOutputBlockedError(reason, stage="tool_output", tool_name=tool_name)

        if callable(check_tool_fn) and callable(set_guard_fn):
            set_guard_fn(_inspect_tool_output)
            installed_callback = True

        try:
            response = self._agent.process_request(user_input)
        finally:
            if installed_callback and callable(set_guard_fn):
                set_guard_fn(None)

        if callable(check_tool_fn) and not installed_callback:
            for tc in self._agent.tool_calls:
                _inspect_tool_output(str(tc.get("result", "")), str(tc.get("tool", "")))
            for doc in self._agent.retrieved_context:
                _inspect_tool_output(doc, "rag_context")

        if self._guard is not None:
            result = self._guard.check_output(response.text, self._session_id)
            if result.blocked:
                raise SecurityBlockedError("Armor blocked output")

        return response.text
