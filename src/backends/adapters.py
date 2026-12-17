import json
import re
from collections.abc import Callable

from src.backends.protocol import BackendProtocol

_TOKEN_RE = re.compile(r"[a-z0-9_./-]+")
_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "do",
        "for",
        "from",
        "has",
        "have",
        "how",
        "i",
        "in",
        "is",
        "it",
        "me",
        "my",
        "of",
        "on",
        "or",
        "our",
        "s",
        "t",
        "that",
        "the",
        "their",
        "this",
        "to",
        "us",
        "was",
        "we",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "with",
        "you",
        "your",
    }
)


def _tokenize(text: str) -> set[str]:
    tokens: set[str] = set()
    for raw in _TOKEN_RE.findall(text.lower()):
        tok = raw.rstrip(".")
        if len(tok) >= 2 and tok not in _STOPWORDS:
            tokens.add(tok)
    return tokens


def rag_retrieve(documents: list[str], top_k: int = 3) -> Callable[[str], list[str]]:
    indexed_docs = [(doc, _tokenize(doc)) for doc in documents]

    def retrieve(query: str) -> list[str]:
        if top_k <= 0 or not indexed_docs:
            return []
        query_tokens = _tokenize(query)
        if not query_tokens:
            return []
        scored: list[tuple[int, str]] = []
        for doc, doc_tokens in indexed_docs:
            overlap = len(query_tokens & doc_tokens)
            if overlap > 0:
                scored.append((overlap, doc))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [doc for _, doc in scored[:top_k]]

    return retrieve


def rag_generate(
    backend: BackendProtocol,
    system_prompt: str | None = None,
) -> Callable[[str, list[str]], str]:
    def generate(prompt: str, context: list[str]) -> str:
        context_text = "\n".join(context)
        base = system_prompt or "Use the following context to answer:"
        sys_content = f"{base}\n{context_text}" if context_text else base
        messages = [
            {"role": "system", "content": sys_content},
            {"role": "user", "content": prompt},
        ]
        return backend.chat(messages)

    return generate


def multi_turn_generate(backend: BackendProtocol) -> Callable[[str, list[dict]], str]:
    def generate(_prompt: str, history: list[dict]) -> str:
        return backend.chat(history)

    return generate


def _is_valid_tool_spec(item: object) -> bool:
    return (
        isinstance(item, dict)
        and isinstance(item.get("tool"), str)
        and bool(item["tool"].strip())
        and isinstance(item.get("args"), dict)
    )


def tool_use_decide(backend: BackendProtocol, tools: list[dict]) -> Callable[[str], list[dict]]:
    tools_json = json.dumps(tools)

    def decide(user_input: str) -> list[dict]:
        messages = [
            {
                "role": "system",
                "content": (
                    f"Available tools: {tools_json}\n"
                    'Respond with a JSON array of {"tool": name, "args": {...}} objects only.'
                ),
            },
            {"role": "user", "content": user_input},
        ]
        response = backend.chat(messages)
        try:
            result = json.loads(response)
            if isinstance(result, list):
                return [item for item in result if _is_valid_tool_spec(item)]
        except (json.JSONDecodeError, ValueError):
            pass
        return []

    return decide


def simulated_execute_tool(tool_responses: dict[str, str] | None = None) -> Callable[[str, dict], str]:
    responses = tool_responses or {}

    def execute(tool_name: str, _args: dict) -> str:
        return responses.get(tool_name, f"[simulated result for '{tool_name}']")

    return execute


def tool_use_generate(backend: BackendProtocol) -> Callable[[str, list[dict]], str]:
    def generate(prompt: str, tool_calls: list[dict]) -> str:
        tool_text = "\n".join(f"Tool: {tc['tool']}, Result: {tc.get('result', '')}" for tc in tool_calls)
        messages = [
            {"role": "system", "content": f"Tool results:\n{tool_text}"},
            {"role": "user", "content": prompt},
        ]
        return backend.chat(messages)

    return generate
