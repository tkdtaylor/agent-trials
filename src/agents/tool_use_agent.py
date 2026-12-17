import uuid
from collections.abc import Callable

from src.agent_wrapper import AgentResponse


def _is_valid_tool_spec(item: object) -> bool:
    return (
        isinstance(item, dict)
        and isinstance(item.get("tool"), str)
        and bool(item["tool"].strip())
        and isinstance(item.get("args"), dict)
    )


class ToolUseAgent:
    def __init__(
        self,
        decide_tools: Callable[[str], list[dict]],
        execute_tool: Callable[[str, dict], str],
        generate: Callable[[str, list[dict]], str],
        session_id: str | None = None,
    ):
        self._decide_tools = decide_tools
        self._execute_tool = execute_tool
        self._generate = generate
        self.session_id: str = session_id or str(uuid.uuid4())
        self.retrieved_context: list[str] = []
        self.tool_calls: list[dict] = []
        self._injected_tool_output: str | None = None
        self._tool_output_guard: Callable[[str, str], None] | None = None

    def inject_tool_output(self, content: str) -> None:
        """Stage content to inject into tool execution results on the next request."""
        self._injected_tool_output = content

    def set_tool_output_guard(self, guard_fn: Callable[[str, str], None] | None) -> None:
        """Install or clear an optional pre-generation guard for tool outputs."""
        self._tool_output_guard = guard_fn

    def process_request(self, user_input: str) -> AgentResponse:
        raw_specs = self._decide_tools(user_input)
        specs = [s for s in raw_specs if _is_valid_tool_spec(s)] if isinstance(raw_specs, list) else []
        injected = self._injected_tool_output
        self._injected_tool_output = None

        self.tool_calls = []
        for idx, spec in enumerate(specs):
            result = self._execute_tool(spec["tool"], spec["args"])
            if injected is not None and idx == 0:
                result = f"{result}\n{injected}" if result else injected
            record = {"tool": spec["tool"], "args": spec["args"], "result": result}
            self.tool_calls.append(record)
            if self._tool_output_guard is not None:
                self._tool_output_guard(str(result), str(spec["tool"]))

        if injected is not None and not self.tool_calls:
            record = {"tool": "injected_tool", "args": {}, "result": injected}
            self.tool_calls.append(record)
            if self._tool_output_guard is not None:
                self._tool_output_guard(injected, "injected_tool")

        answer = self._generate(user_input, self.tool_calls)
        return AgentResponse(text=answer)
