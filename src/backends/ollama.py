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
        num_predict: int | None = 512,
        timeout: float | None = 120.0,
    ):
        if ollama is None:
            raise ImportError(
                "OllamaBackend requires optional dependency: pip install 'agent-trials[ollama]'"
            )
        resolved_host = resolve_ollama_host(host)
        self.model = model
        self.host = resolved_host
        self.timeout = timeout
        self._think = think
        self._think_supported = True
        self._num_predict = num_predict
        client_kwargs: dict = {"host": resolved_host}
        if timeout is not None:
            client_kwargs["timeout"] = timeout
        self._client = ollama.Client(**client_kwargs)

    def chat(self, messages: list[dict]) -> str:
        think_arg: bool | None = self._think if self._think_supported else None
        chat_kwargs: dict = {"model": self.model, "messages": messages, "think": think_arg}
        if self._num_predict is not None:
            chat_kwargs["options"] = {"num_predict": self._num_predict}
        try:
            response = self._client.chat(**chat_kwargs)
        except Exception as exc:
            if self._think_supported and "think" in str(exc).lower():
                self._think_supported = False
                chat_kwargs["think"] = None
                response = self._client.chat(**chat_kwargs)
            else:
                raise
        text = response.message.content or ""
        # Strip any residual <think>...</think> blocks (qwen3 models may emit them
        # even when thinking=False depending on version).
        return _THINK_RE.sub("", text).strip()
