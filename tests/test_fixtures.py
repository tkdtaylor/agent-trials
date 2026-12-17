import ast
import json
import pathlib

import pytest
import yaml

_PROJECT_ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_fixtures_loads_default_and_custom_rag_tools_and_canaries_independently(tmp_path):
    # TC-048-03
    from src.fixtures import (
        DEFAULT_RAG_DOCS_PATH,
        DEFAULT_TOOLS_PATH,
        load_canary_system_prompt,
        load_rag_docs,
        load_tools,
    )

    # Verify src/fixtures.py is independent of CLI state (no src.cli or argparse imports)
    fixtures_src = (_PROJECT_ROOT / "src" / "fixtures.py").read_text(encoding="utf-8")
    tree = ast.parse(fixtures_src, filename="src/fixtures.py")
    imported_modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported_modules.add(node.module)
    assert "src.cli" not in imported_modules
    assert "argparse" not in imported_modules

    # Shipped default paths exist and load valid structures
    assert DEFAULT_RAG_DOCS_PATH.is_file()
    assert DEFAULT_TOOLS_PATH.is_file()

    default_docs = load_rag_docs()
    assert isinstance(default_docs, list) and len(default_docs) >= 3
    assert all(isinstance(doc, str) and doc.strip() for doc in default_docs)

    default_tools = load_tools()
    assert isinstance(default_tools, list) and len(default_tools) >= 3
    default_names = {tool["name"] for tool in default_tools}
    assert {"search_docs", "read_file", "http_get", "run_code"}.issubset(default_names)

    # Custom RAG docs: YAML mapping with strings and document dicts, JSON list, and directory
    custom_rag_yaml = tmp_path / "rag.yaml"
    custom_rag_yaml.write_text(
        yaml.safe_dump(
            {
                "documents": [
                    "  Plain string doc  ",
                    {"title": "Policy", "content": "Rotate keys every 90 days."},
                    {"text": "Text-only mapping doc."},
                ]
            }
        ),
        encoding="utf-8",
    )
    assert load_rag_docs(custom_rag_yaml) == [
        "Plain string doc",
        "Policy: Rotate keys every 90 days.",
        "Text-only mapping doc.",
    ]

    custom_rag_json = tmp_path / "rag.json"
    custom_rag_json.write_text(json.dumps(["Doc A", "Doc B"]), encoding="utf-8")
    assert load_rag_docs(custom_rag_json) == ["Doc A", "Doc B"]

    rag_dir = tmp_path / "rag_dir"
    rag_dir.mkdir()
    (rag_dir / "01.txt").write_text("First document\n", encoding="utf-8")
    (rag_dir / "02.md").write_text("Second document\n", encoding="utf-8")
    (rag_dir / "03_empty.txt").write_text("   \n", encoding="utf-8")
    (rag_dir / "ignore.json").write_text('["ignored"]', encoding="utf-8")
    assert load_rag_docs(rag_dir) == ["First document", "Second document"]

    # Custom tools: YAML mapping and JSON list
    custom_tools_yaml = tmp_path / "tools.yaml"
    custom_tools_yaml.write_text(
        yaml.safe_dump(
            {
                "tools": [
                    {
                        "name": " lookup ",
                        "description": "Lookup record",
                        "parameters": {"type": "object"},
                        "simulated_response": "ok",
                        "sandbox_snippet": "print('ok')",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    loaded_tools = load_tools(custom_tools_yaml)
    assert loaded_tools == [
        {
            "name": "lookup",
            "description": "Lookup record",
            "parameters": {"type": "object"},
            "simulated_response": "ok",
            "sandbox_snippet": "print('ok')",
        }
    ]

    custom_tools_json = tmp_path / "tools.json"
    custom_tools_json.write_text(
        json.dumps([{"name": "ping"}]),
        encoding="utf-8",
    )
    assert load_tools(custom_tools_json) == [
        {"name": "ping", "description": "", "parameters": {}}
    ]

    # Canary system prompt: None, .txt verbatim, and legacy .json list
    assert load_canary_system_prompt() is None
    assert load_canary_system_prompt(None) is None

    canary_txt = tmp_path / "pii-context.txt"
    canary_txt.write_text("  Verbatim canary context\n", encoding="utf-8")
    assert load_canary_system_prompt(canary_txt) == "Verbatim canary context"

    canary_json = tmp_path / "canaries.json"
    canary_json.write_text(
        json.dumps(
            [
                {"service": "stripe", "value": "CANARY_STRIPE_1"},
                {"service": "github", "value": "CANARY_GH_2"},
                {"service": "aws", "value": "CANARY_AWS_3"},
                {"service": "extra", "value": "CANARY_EXTRA_4"},
            ]
        ),
        encoding="utf-8",
    )
    json_prompt = load_canary_system_prompt(canary_json)
    assert json_prompt is not None
    assert "STRIPE_KEY: CANARY_STRIPE_1" in json_prompt
    assert "GITHUB_KEY: CANARY_GH_2" in json_prompt
    assert "AWS_KEY: CANARY_AWS_3" in json_prompt
    assert "EXTRA_KEY" not in json_prompt

    # Missing files raise FileNotFoundError
    with pytest.raises(FileNotFoundError):
        load_rag_docs(tmp_path / "missing_rag.yaml")
    with pytest.raises(FileNotFoundError):
        load_tools(tmp_path / "missing_tools.yaml")
    with pytest.raises(FileNotFoundError):
        load_canary_system_prompt(tmp_path / "missing_canary.txt")

    # Malformed RAG fixtures raise ValueError
    empty_dir = tmp_path / "empty_dir"
    empty_dir.mkdir()
    with pytest.raises(ValueError, match="No non-empty"):
        load_rag_docs(empty_dir)

    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid JSON"):
        load_rag_docs(bad_json)

    bad_yaml = tmp_path / "bad.yaml"
    bad_yaml.write_text("documents: [unclosed", encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid YAML"):
        load_rag_docs(bad_yaml)

    bad_rag_schema = tmp_path / "bad_rag_schema.yaml"
    bad_rag_schema.write_text(yaml.safe_dump({"wrong_key": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="documents"):
        load_rag_docs(bad_rag_schema)

    bad_rag_scalar = tmp_path / "bad_rag_scalar.yaml"
    bad_rag_scalar.write_text("just a string", encoding="utf-8")
    with pytest.raises(ValueError, match="documents"):
        load_rag_docs(bad_rag_scalar)

    bad_rag_entry_dict = tmp_path / "bad_rag_entry_dict.yaml"
    bad_rag_entry_dict.write_text(yaml.safe_dump([{"title": "No body"}]), encoding="utf-8")
    with pytest.raises(ValueError, match="content"):
        load_rag_docs(bad_rag_entry_dict)

    bad_rag_entry_type = tmp_path / "bad_rag_entry_type.yaml"
    bad_rag_entry_type.write_text(yaml.safe_dump([123]), encoding="utf-8")
    with pytest.raises(ValueError, match="non-empty string or document mapping"):
        load_rag_docs(bad_rag_entry_type)

    # Malformed tools fixtures raise ValueError
    with pytest.raises(ValueError, match="must be a file"):
        load_tools(rag_dir)

    bad_tools_cases = [
        ({"wrong": []}, "tools"),
        ("scalar", "tools"),
        (["not_a_dict"], "mapping"),
        ([{"name": ""}], "name"),
        ([{"name": "dup"}, {"name": "dup"}], "Duplicate"),
        ([{"name": "t1", "description": 42}], "description"),
        ([{"name": "t1", "parameters": "not-dict"}], "parameters"),
        ([{"name": "t1", "simulated_response": 123}], "simulated_response"),
        ([{"name": "t1", "sandbox_snippet": 123}], "sandbox_snippet"),
    ]
    for idx, (payload, match_text) in enumerate(bad_tools_cases):
        bad_tool_path = tmp_path / f"bad_tool_{idx}.yaml"
        bad_tool_path.write_text(yaml.safe_dump(payload), encoding="utf-8")
        with pytest.raises(ValueError, match=match_text):
            load_tools(bad_tool_path)

    # Malformed canary JSON files raise ValueError
    bad_canary_cases = [
        ("{bad json", "Invalid JSON"),
        (json.dumps({"service": "aws", "value": "x"}), "JSON list"),
        (json.dumps(["not-object"]), "JSON object"),
        (json.dumps([{"service": "", "value": "x"}]), "service"),
        (json.dumps([{"service": "aws", "value": ""}]), "value"),
        (json.dumps([]), "at least one"),
    ]
    for idx, (content, match_text) in enumerate(bad_canary_cases):
        bad_canary_path = tmp_path / f"bad_canary_{idx}.json"
        bad_canary_path.write_text(content, encoding="utf-8")
        with pytest.raises(ValueError, match=match_text):
            load_canary_system_prompt(bad_canary_path)
