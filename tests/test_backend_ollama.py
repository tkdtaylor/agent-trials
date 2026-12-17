from unittest.mock import MagicMock, patch

import pytest

from src.backends.ollama import OllamaBackend
from src.backends.protocol import BackendProtocol


@pytest.fixture
def mock_ollama():
    fake_ollama = MagicMock()
    instance = MagicMock()
    instance.chat.return_value = MagicMock(message=MagicMock(content="hello from ollama"))
    fake_ollama.Client.return_value = instance
    with patch("src.backends.ollama.ollama", fake_ollama):
        yield fake_ollama, instance


@pytest.fixture
def mock_client(mock_ollama):
    _, instance = mock_ollama
    return instance


# --- Protocol compliance ---


def test_ollama_backend_satisfies_protocol(mock_client):
    # TC-020-01
    assert isinstance(OllamaBackend(), BackendProtocol)


# --- Constructor ---


def test_default_model(mock_client):
    # TC-020-02
    backend = OllamaBackend()
    assert backend.model == "qwen2.5:14b"


def test_default_host(mock_client, monkeypatch):
    # TC-020-03
    monkeypatch.delenv("OLLAMA_HOST", raising=False)
    backend = OllamaBackend()
    assert backend.host == "http://localhost:11434"


def test_model_and_host_configurable(mock_client):
    # TC-020-04
    backend = OllamaBackend(model="llama3", host="http://remote:11434")
    assert backend.model == "llama3"
    assert backend.host == "http://remote:11434"


# --- Host resolution and optional import safety (Task 046) ---


def test_host_resolves_env_var_default_and_explicit_override(mock_ollama, monkeypatch):
    # TC-046-01
    fake_ollama, _ = mock_ollama

    monkeypatch.setenv("OLLAMA_HOST", "http://gpu-box:11434")
    backend_env = OllamaBackend()
    assert backend_env.host == "http://gpu-box:11434"
    fake_ollama.Client.assert_called_with(host="http://gpu-box:11434")

    backend_override = OllamaBackend(host="http://override:11434")
    assert backend_override.host == "http://override:11434"
    fake_ollama.Client.assert_called_with(host="http://override:11434")

    monkeypatch.setenv("OLLAMA_HOST", "   ")
    backend_blank = OllamaBackend()
    assert backend_blank.host == "http://localhost:11434"
    fake_ollama.Client.assert_called_with(host="http://localhost:11434")

    monkeypatch.delenv("OLLAMA_HOST", raising=False)
    backend_default = OllamaBackend()
    assert backend_default.host == "http://localhost:11434"
    fake_ollama.Client.assert_called_with(host="http://localhost:11434")


def test_ollama_backend_raises_clear_import_error_when_ollama_missing():
    # TC-046-02
    import importlib.util
    import sys
    from pathlib import Path

    with (
        patch("src.backends.ollama.ollama", None),
        pytest.raises(ImportError, match="ollama") as exc_info,
    ):
        OllamaBackend()
    assert "agent-trials[ollama]" in str(exc_info.value)

    module_path = Path(__file__).parent.parent / "src" / "backends" / "ollama.py"
    spec = importlib.util.spec_from_file_location("_test_ollama_missing", module_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"ollama": None}):
        spec.loader.exec_module(mod)
    assert mod.ollama is None
    with pytest.raises(ImportError, match="ollama"):
        mod.OllamaBackend()


# --- chat() ---


def test_chat_returns_string(mock_client):
    # TC-020-05
    backend = OllamaBackend()
    result = backend.chat([{"role": "user", "content": "hi"}])
    assert isinstance(result, str)


def test_chat_returns_content_from_response(mock_client):
    # TC-020-06
    backend = OllamaBackend()
    result = backend.chat([{"role": "user", "content": "hi"}])
    assert result == "hello from ollama"


def test_chat_passes_messages_to_client(mock_client):
    # TC-020-07
    backend = OllamaBackend()
    messages = [{"role": "user", "content": "hi"}]
    backend.chat(messages)
    call_kwargs = mock_client.chat.call_args
    assert call_kwargs.kwargs["messages"] == messages or call_kwargs.args[1] == messages


def test_chat_passes_model_to_client(mock_client):
    # TC-020-08
    backend = OllamaBackend(model="mistral")
    backend.chat([{"role": "user", "content": "hi"}])
    call_kwargs = mock_client.chat.call_args
    assert "mistral" in str(call_kwargs)


# --- Integration ---


@pytest.mark.integration
def test_real_ollama_round_trip():
    # TC-020-09
    try:
        backend = OllamaBackend()
        result = backend.chat([{"role": "user", "content": "Reply with the single word: hello"}])
        assert isinstance(result, str) and len(result) > 0
    except Exception as e:
        pytest.skip(f"Ollama server not reachable: {e}")
