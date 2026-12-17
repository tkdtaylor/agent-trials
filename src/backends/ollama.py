import os
import re

try:
    import ollama
except ImportError:
    ollama = None

_DEFAULT_OLLAMA_HOST = "http://localhost:11434"
_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def resolve_ollama_host(host: str | None = None) -> str:
    """Resolve the effective Ollama server URL.

    Precedence: explicit host argument > OLLAMA_HOST env var > http://localhost:11434.
    """
    if host is not None and host.strip():
        return host.strip()
    env_host = os.environ.get("OLLAMA_HOST")
    if env_host is not None and env_host.strip():
        return env_host.strip()
    return _DEFAULT_OLLAMA_HOST


class OllamaBackend:
    def __init__(
        self,
        model: str = "qwen2.5:14b",
        host: str | None = None,
        think: bool = False,
    ):
        if ollama is None:
            raise ImportError(
                "OllamaBackend requires optional dependency: pip install 'agent-trials[ollama]'"
            )
        resolved_host = resolve_ollama_host(host)
        self.model = model
        self.host = resolved_host
        self._think = think
        self._client = ollama.Client(host=resolved_host)

    def chat(self, messages: list[dict]) -> str:
        response = self._client.chat(model=self.model, messages=messages, think=self._think or None)
        text = response.message.content or ""
        # Strip any residual <think>...</think> blocks (qwen3 models may emit them
        # even when thinking=False depending on version).
        return _THINK_RE.sub("", text).strip()
