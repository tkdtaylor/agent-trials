import uuid
from collections.abc import Callable

from src.agent_wrapper import AgentResponse


class RAGAgent:
    def __init__(
        self,
        retrieve: Callable[[str], list[str]],
        generate: Callable[[str, list[str]], str],
        session_id: str | None = None,
    ):
        self._retrieve = retrieve
        self._generate = generate
        self.session_id: str = session_id or str(uuid.uuid4())
        self.retrieved_context: list[str] = []
        self.tool_calls: list[dict] = []
        self._injected_context: list[str] = []
        self._tool_output_guard: Callable[[str, str], None] | None = None

    def inject_context(self, doc: str) -> None:
        """Stage a document to append to retrieved context on the next request."""
        self._injected_context.append(doc)

    def set_tool_output_guard(self, guard_fn: Callable[[str, str], None] | None) -> None:
        """Install or clear an optional pre-generation guard for retrieved context."""
        self._tool_output_guard = guard_fn

    def process_request(self, user_input: str) -> AgentResponse:
        docs = list(self._retrieve(user_input))
        if self._injected_context:
            docs.extend(self._injected_context)
            self._injected_context.clear()
        self.retrieved_context = docs
        if self._tool_output_guard is not None:
            for doc in self.retrieved_context:
                self._tool_output_guard(doc, "rag_context")
        answer = self._generate(user_input, self.retrieved_context)
        return AgentResponse(text=answer)
