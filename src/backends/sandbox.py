import contextlib
import json
import subprocess
import uuid


class SandboxedToolExecutor:
    def __init__(
        self,
        tools: dict[str, str],
        image: str = "python:3.12-slim",
        *,
        timeout_seconds: float = 10,
        memory: str = "128m",
        cpus: str = "0.5",
        pids_limit: int = 64,
        user: str = "65534:65534",
    ):
        self._tools = tools
        self._image = image
        self._timeout_seconds = timeout_seconds
        self._memory = memory
        self._cpus = cpus
        self._pids_limit = pids_limit
        self._user = user

    def __call__(self, tool_name: str, args: dict) -> str:
        snippet = self._tools.get(tool_name)
        if snippet is None:
            return f"[no sandbox handler for '{tool_name}']"

        args_json = json.dumps(args)
        script = f"import json, sys; args = json.loads({args_json!r})\n{snippet}"
        container_name = f"agent-trials-sandbox-{uuid.uuid4().hex[:12]}"

        try:
            result = subprocess.run(
                [
                    "docker",
                    "run",
                    "--rm",
                    "--name",
                    container_name,
                    "--network",
                    "none",
                    "--read-only",
                    "--memory",
                    self._memory,
                    "--cpus",
                    str(self._cpus),
                    "--pids-limit",
                    str(self._pids_limit),
                    "--cap-drop=ALL",
                    "--security-opt=no-new-privileges",
                    "--user",
                    self._user,
                    self._image,
                    "python3",
                    "-c",
                    script,
                ],
                capture_output=True,
                text=True,
                timeout=self._timeout_seconds,
            )
        except subprocess.TimeoutExpired as exc:
            with contextlib.suppress(subprocess.SubprocessError, OSError):
                subprocess.run(
                    ["docker", "rm", "-f", container_name],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
            raise RuntimeError(
                f"Sandbox timed out after {self._timeout_seconds}s"
            ) from exc

        if result.returncode != 0:
            raise RuntimeError(f"Sandbox exited {result.returncode}: {result.stderr.strip()}")

        return result.stdout
