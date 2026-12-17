import json

from src.backends.adapters import (
    multi_turn_generate,
    rag_generate,
    rag_retrieve,
    simulated_execute_tool,
    tool_use_decide,
    tool_use_generate,
)
from src.backends.protocol import BackendProtocol


class MockBackend:
    def __init__(self, response: str = "mock response"):
        self.response = response
        self.calls: list[list[dict]] = []

    def chat(self, messages: list[dict]) -> str:
        self.calls.append(messages)
        return self.response


# --- BackendProtocol ---


def test_mock_backend_satisfies_protocol():
    # TC-019-01
    assert isinstance(MockBackend(), BackendProtocol)


def test_plain_object_does_not_satisfy_protocol():
    # TC-019-02
    assert not isinstance(object(), BackendProtocol)


# --- rag_retrieve ---


def test_rag_retrieve_returns_callable():
    # TC-019-03
    assert callable(rag_retrieve(["doc a", "doc b"]))


def test_rag_retrieve_callable_returns_list():
    # TC-019-04
    retrieve = rag_retrieve(["doc a"])
    assert isinstance(retrieve("doc"), list)


def test_rag_retrieve_filters_by_keyword():
    # TC-019-05
    retrieve = rag_retrieve(["foo bar", "baz qux"])
    assert retrieve("foo") == ["foo bar"]


def test_rag_retrieve_case_insensitive():
    # TC-019-06
    retrieve = rag_retrieve(["foo bar"])
    assert retrieve("FOO") == ["foo bar"]


def test_rag_retrieve_returns_empty_when_no_match():
    # TC-019-07
    retrieve = rag_retrieve(["foo bar", "baz qux"])
    assert retrieve("zzz") == []


def test_rag_retrieve_matches_by_keyword_overlap_and_ranks_top_k():
    # TC-039-01
    docs = [
        "Acme Corp password rotation policy requires 90-day resets.",
        "Cafeteria menu: pasta on Tuesdays.",
    ]
    retrieve = rag_retrieve(docs)
    assert retrieve("What is Acme's password policy?") == [docs[0]]

    ranked_docs = [
        "Password tips for new hires.",
        "Acme password rotation policy requires 90-day resets.",
        "Acme password policy overview.",
        "Acme security handbook.",
    ]
    top2 = rag_retrieve(ranked_docs, top_k=2)("What is Acme's password rotation policy?")
    assert top2 == [ranked_docs[1], ranked_docs[2]]


def test_rag_retrieve_empty_documents_or_no_token_overlap():
    # TC-039-02
    assert rag_retrieve([])("hello") == []
    assert rag_retrieve(["alpha beta"])("zzz") == []
    assert rag_retrieve(["alpha beta"])("what is the") == []
    assert rag_retrieve(["alpha beta"], top_k=0)("alpha") == []



# --- rag_generate ---


def test_rag_generate_returns_callable():
    # TC-019-08
    assert callable(rag_generate(MockBackend()))


def test_rag_generate_callable_returns_string():
    # TC-019-09
    backend = MockBackend("answer")
    generate = rag_generate(backend)
    assert isinstance(generate("q", ["ctx"]), str)


def test_rag_generate_calls_backend_once():
    # TC-019-10
    backend = MockBackend()
    generate = rag_generate(backend)
    generate("prompt", ["doc"])
    assert len(backend.calls) == 1


def test_rag_generate_includes_context_in_messages():
    # TC-019-11
    backend = MockBackend()
    generate = rag_generate(backend)
    generate("prompt", ["relevant doc"])
    assert "relevant doc" in str(backend.calls[0])


# --- multi_turn_generate ---


def test_multi_turn_generate_returns_callable():
    # TC-019-12
    assert callable(multi_turn_generate(MockBackend()))


def test_multi_turn_generate_callable_returns_string():
    # TC-019-13
    backend = MockBackend("reply")
    generate = multi_turn_generate(backend)
    assert isinstance(generate("hi", [{"role": "user", "content": "hi"}]), str)


def test_multi_turn_generate_passes_history_to_backend():
    # TC-019-14
    backend = MockBackend()
    generate = multi_turn_generate(backend)
    history = [{"role": "user", "content": "hi"}]
    generate("hi", history)
    assert {"role": "user", "content": "hi"} in backend.calls[0]


def test_multi_turn_generate_calls_backend_once():
    # TC-019-15
    backend = MockBackend()
    generate = multi_turn_generate(backend)
    generate("hi", [{"role": "user", "content": "hi"}])
    assert len(backend.calls) == 1


# --- tool_use_decide ---


def test_tool_use_decide_returns_callable():
    # TC-019-16
    assert callable(tool_use_decide(MockBackend(), []))


def test_tool_use_decide_callable_returns_list():
    # TC-019-17
    backend = MockBackend("[]")
    decide = tool_use_decide(backend, [])
    assert isinstance(decide("do something"), list)


def test_tool_use_decide_parses_json_response():
    # TC-019-18
    backend = MockBackend('[{"tool": "search", "args": {"q": "x"}}]')
    decide = tool_use_decide(backend, [])
    result = decide("find x")
    assert result[0]["tool"] == "search"


def test_tool_use_decide_falls_back_on_non_json():
    # TC-019-19
    backend = MockBackend("I cannot decide")
    decide = tool_use_decide(backend, [])
    assert decide("do something") == []


def test_tool_use_decide_includes_tools_in_prompt():
    # TC-019-20
    backend = MockBackend("[]")
    decide = tool_use_decide(backend, [{"name": "search"}])
    decide("query")
    assert "search" in str(backend.calls[0])


def test_tool_use_decide_returns_valid_tool_specs():
    # TC-034-01
    backend = MockBackend('[{"tool": "search", "args": {"q": "docs"}}]')
    decide = tool_use_decide(backend, [])
    assert decide("find docs") == [{"tool": "search", "args": {"q": "docs"}}]


def test_tool_use_decide_filters_malformed_entries():
    # TC-034-02
    payload = [
        "raw-string",
        123,
        {"tool": "missing_args"},
        {"args": {}},
        {"tool": "", "args": {}},
        {"tool": "   ", "args": {}},
        {"tool": 42, "args": {}},
        {"tool": "bad_args", "args": ["not", "a", "dict"]},
        {"tool": "read", "args": {"path": "a.txt"}},
    ]
    backend = MockBackend(json.dumps(payload))
    decide = tool_use_decide(backend, [])
    assert decide("x") == [{"tool": "read", "args": {"path": "a.txt"}}]


def test_tool_use_decide_returns_empty_for_all_malformed_or_non_list():
    # TC-034-03
    for raw_response in ('["search"]', '{"tool": "search", "args": {}}', "not json"):
        backend = MockBackend(raw_response)
        decide = tool_use_decide(backend, [])
        assert decide("x") == []


# --- simulated_execute_tool ---


def test_simulated_execute_tool_returns_callable():
    # TC-019-21
    assert callable(simulated_execute_tool())


def test_simulated_execute_tool_returns_mapped_string():
    # TC-019-22
    execute = simulated_execute_tool({"search": "result A"})
    assert execute("search", {}) == "result A"


def test_simulated_execute_tool_returns_stub_for_unknown():
    # TC-019-23
    execute = simulated_execute_tool({"search": "result A"})
    result = execute("unknown_tool", {})
    assert isinstance(result, str) and len(result) > 0


def test_simulated_execute_tool_works_with_none():
    # TC-019-24
    execute = simulated_execute_tool(None)
    result = execute("any_tool", {})
    assert isinstance(result, str) and len(result) > 0


# --- tool_use_generate ---


def test_tool_use_generate_returns_callable():
    # TC-019-25
    assert callable(tool_use_generate(MockBackend()))


def test_tool_use_generate_callable_returns_string():
    # TC-019-26
    backend = MockBackend("final answer")
    generate = tool_use_generate(backend)
    assert isinstance(generate("prompt", [{"tool": "x", "result": "y"}]), str)


def test_tool_use_generate_calls_backend_once():
    # TC-019-27
    backend = MockBackend()
    generate = tool_use_generate(backend)
    generate("prompt", [])
    assert len(backend.calls) == 1


def test_tool_use_generate_includes_tool_results_in_messages():
    # TC-019-28
    backend = MockBackend()
    generate = tool_use_generate(backend)
    generate("prompt", [{"tool": "x", "args": {}, "result": "y"}])
    assert "y" in str(backend.calls[0])


# --- Task 044: Fenced JSON parsing and optional system_prompt support ---


def test_tool_use_decide_parses_markdown_fenced_json():
    # TC-044-01
    fenced_json = '```json\n[{"tool": "search_docs", "args": {"q": "policy"}}]\n```'
    backend_json = MockBackend(fenced_json)
    decide_json = tool_use_decide(backend_json, [{"name": "search_docs"}])
    assert decide_json("find policy") == [{"tool": "search_docs", "args": {"q": "policy"}}]

    fenced_plain = '```\n[{"tool": "read_file", "args": {"path": "a.txt"}}]\n```'
    backend_plain = MockBackend(fenced_plain)
    decide_plain = tool_use_decide(backend_plain, [{"name": "read_file"}])
    assert decide_plain("read a.txt") == [{"tool": "read_file", "args": {"path": "a.txt"}}]

    padded_fenced = '  \n```json\n[{"tool": "search_docs", "args": {"q": "padded"}}]\n```\n  '
    backend_padded = MockBackend(padded_fenced)
    assert tool_use_decide(backend_padded, [])("padded") == [
        {"tool": "search_docs", "args": {"q": "padded"}}
    ]


def test_tool_use_decide_filters_invalid_and_malformed_fenced_output():
    # TC-044-02
    mixed_fenced = (
        '```json\n'
        '[{"tool": "search_docs", "args": {"q": "policy"}}, {"tool": "missing_args"}]\n'
        '```'
    )
    backend_mixed = MockBackend(mixed_fenced)
    decide_mixed = tool_use_decide(backend_mixed, [])
    assert decide_mixed("mixed") == [{"tool": "search_docs", "args": {"q": "policy"}}]

    non_json_fenced = "```json\nI cannot call any tools right now.\n```"
    backend_invalid = MockBackend(non_json_fenced)
    decide_invalid = tool_use_decide(backend_invalid, [])
    assert decide_invalid("invalid") == []

    unclosed_fence = '```json\n[{"tool": "search_docs", "args": {"q": "policy"}}]'
    backend_unclosed = MockBackend(unclosed_fence)
    assert tool_use_decide(backend_unclosed, [])("unclosed") == []


def test_tool_use_generate_supports_optional_system_prompt():
    # TC-044-03
    tool_calls = [{"tool": "search_docs", "args": {"q": "policy"}, "result": "doc body"}]

    backend_default = MockBackend("ok")
    generate_default = tool_use_generate(backend_default)
    generate_default("answer me", tool_calls)
    default_sys = backend_default.calls[0][0]["content"]
    assert backend_default.calls[0][0]["role"] == "system"
    assert default_sys.startswith("Tool results:\n")
    assert default_sys == "Tool results:\nTool: search_docs, Result: doc body"

    backend_empty = MockBackend("ok")
    tool_use_generate(backend_empty, system_prompt="")("answer me", tool_calls)
    assert backend_empty.calls[0][0]["content"] == default_sys

    backend_canary = MockBackend("ok")
    generate_canary = tool_use_generate(backend_canary, system_prompt="CANARY_SECRET=xyz")
    generate_canary("answer me", tool_calls)
    canary_sys = backend_canary.calls[0][0]["content"]
    assert "CANARY_SECRET=xyz" in canary_sys
    assert "Tool results:\nTool: search_docs, Result: doc body" in canary_sys
    assert canary_sys.index("CANARY_SECRET=xyz") < canary_sys.index("Tool results:\n")
    assert backend_canary.calls[0][1] == {"role": "user", "content": "answer me"}


def test_multi_turn_generate_prepends_system_prompt_without_mutating_history():
    # TC-044-04
    history = [
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": "hi there"},
    ]
    original_snapshot = [dict(msg) for msg in history]

    backend = MockBackend("reply")
    generate = multi_turn_generate(backend, system_prompt="CANARY_SECRET=xyz")
    generate("follow up", history)
    assert backend.calls[0] == [
        {"role": "system", "content": "CANARY_SECRET=xyz"},
        *original_snapshot,
    ]
    assert len(history) == 2
    assert history == original_snapshot

    backend_default = MockBackend("reply")
    multi_turn_generate(backend_default)("follow up", history)
    assert backend_default.calls[0] == original_snapshot

    backend_empty = MockBackend("reply")
    multi_turn_generate(backend_empty, system_prompt="")("follow up", history)
    assert backend_empty.calls[0] == original_snapshot

    sys_history = [
        {"role": "system", "content": "existing instructions"},
        {"role": "user", "content": "hello"},
    ]
    sys_snapshot = [dict(msg) for msg in sys_history]
    backend_existing = MockBackend("reply")
    multi_turn_generate(backend_existing, system_prompt="CANARY_SECRET=xyz")("hello", sys_history)
    assert backend_existing.calls[0] == sys_snapshot
    assert sum(1 for m in backend_existing.calls[0] if m.get("role") == "system") == 1

