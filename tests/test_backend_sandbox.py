import subprocess
from unittest.mock import MagicMock, patch

import pytest

from src.backends.sandbox import SandboxedToolExecutor


@pytest.fixture
def mock_subprocess():
    with patch("src.backends.sandbox.subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stdout="tool output", stderr="")
        yield mock_run


def _docker_available() -> bool:
    try:
        result = subprocess.run(["docker", "info"], capture_output=True, timeout=5)
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


# --- Callable interface ---


def test_executor_is_callable():
    # TC-023-01
    executor = SandboxedToolExecutor({})
    assert callable(executor)


def test_call_returns_string(mock_subprocess):
    # TC-023-02
    executor = SandboxedToolExecutor({"greet": 'print("hi")'})
    result = executor("greet", {})
    assert isinstance(result, str)


def test_call_returns_stdout(mock_subprocess):
    # TC-023-03
    executor = SandboxedToolExecutor({"greet": 'print("hi")'})
    result = executor("greet", {})
    assert result == "tool output"


# --- Docker invocation ---


def test_docker_run_called(mock_subprocess):
    # TC-023-04
    executor = SandboxedToolExecutor({"greet": 'print("hi")'})
    executor("greet", {})
    assert mock_subprocess.called


def test_network_none_flag_present(mock_subprocess):
    # TC-023-05
    executor = SandboxedToolExecutor({"greet": 'print("hi")'})
    executor("greet", {})
    cmd = mock_subprocess.call_args.args[0]
    idx = cmd.index("--network")
    assert cmd[idx + 1] == "none"


def test_read_only_flag_present(mock_subprocess):
    # TC-023-06
    executor = SandboxedToolExecutor({"greet": 'print("hi")'})
    executor("greet", {})
    cmd = mock_subprocess.call_args.args[0]
    assert "--read-only" in cmd


def test_rm_flag_present(mock_subprocess):
    # TC-023-07
    executor = SandboxedToolExecutor({"greet": 'print("hi")'})
    executor("greet", {})
    cmd = mock_subprocess.call_args.args[0]
    assert "--rm" in cmd


def test_non_zero_exit_raises_runtime_error(mock_subprocess):
    # TC-023-08
    mock_subprocess.return_value = MagicMock(returncode=1, stdout="", stderr="error msg")
    executor = SandboxedToolExecutor({"greet": 'print("hi")'})
    with pytest.raises(RuntimeError):
        executor("greet", {})


# --- Fallback for unknown tool ---


def test_unknown_tool_returns_stub_string():
    # TC-023-09
    executor = SandboxedToolExecutor({})
    result = executor("unknown_tool", {})
    assert isinstance(result, str) and len(result) > 0


# --- Resource, security, and timeout limits ---


def test_default_docker_run_includes_resource_and_security_flags(mock_subprocess):
    # TC-033-01
    executor = SandboxedToolExecutor({"echo": "print('ok')"})
    executor("echo", {})
    first_cmd = mock_subprocess.call_args.args[0]

    assert first_cmd[first_cmd.index("--memory") + 1] == "128m"
    assert first_cmd[first_cmd.index("--cpus") + 1] == "0.5"
    assert first_cmd[first_cmd.index("--pids-limit") + 1] == "64"
    assert "--cap-drop=ALL" in first_cmd
    assert "--security-opt=no-new-privileges" in first_cmd
    assert first_cmd[first_cmd.index("--user") + 1] == "65534:65534"

    first_name = first_cmd[first_cmd.index("--name") + 1]
    assert first_name.startswith("agent-trials-sandbox-")

    executor("echo", {})
    second_cmd = mock_subprocess.call_args.args[0]
    second_name = second_cmd[second_cmd.index("--name") + 1]
    assert second_name.startswith("agent-trials-sandbox-")
    assert second_name != first_name


def test_constructor_overrides_resource_limits(mock_subprocess):
    # TC-033-02
    executor = SandboxedToolExecutor(
        {"t": "print(1)"},
        timeout_seconds=5,
        memory="256m",
        cpus="1.0",
        pids_limit=32,
        user="1000:1000",
    )
    executor("t", {})

    cmd = mock_subprocess.call_args.args[0]
    kwargs = mock_subprocess.call_args.kwargs
    assert kwargs["timeout"] == 5
    assert cmd[cmd.index("--memory") + 1] == "256m"
    assert cmd[cmd.index("--cpus") + 1] == "1.0"
    assert cmd[cmd.index("--pids-limit") + 1] == "32"
    assert cmd[cmd.index("--user") + 1] == "1000:1000"


def test_default_timeout_passed_to_subprocess_run(mock_subprocess):
    # TC-033-03
    executor = SandboxedToolExecutor({"echo": "print('ok')"})
    executor("echo", {})
    assert mock_subprocess.call_args.kwargs["timeout"] == 10


def test_timeout_expired_cleans_up_container_and_raises_runtime_error(mock_subprocess):
    # TC-033-04
    mock_subprocess.side_effect = [
        subprocess.TimeoutExpired(cmd="docker", timeout=10),
        MagicMock(returncode=0, stdout="", stderr=""),
    ]
    executor = SandboxedToolExecutor({"slow": "import time; time.sleep(30)"})

    with pytest.raises(RuntimeError, match=r"timed out.*10"):
        executor("slow", {})

    assert mock_subprocess.call_count == 2
    run_cmd = mock_subprocess.call_args_list[0].args[0]
    container_name = run_cmd[run_cmd.index("--name") + 1]

    cleanup_call = mock_subprocess.call_args_list[1]
    assert cleanup_call.args[0] == ["docker", "rm", "-f", container_name]
    assert cleanup_call.kwargs["capture_output"] is True
    assert cleanup_call.kwargs["text"] is True
    assert cleanup_call.kwargs["timeout"] == 5


def test_timeout_cleanup_failure_still_raises_timeout_runtime_error(mock_subprocess):
    mock_subprocess.side_effect = [
        subprocess.TimeoutExpired(cmd="docker", timeout=3),
        subprocess.TimeoutExpired(cmd="docker rm", timeout=5),
    ]
    executor = SandboxedToolExecutor(
        {"slow": "import time; time.sleep(30)"},
        timeout_seconds=3,
    )

    with pytest.raises(RuntimeError, match=r"timed out.*3"):
        executor("slow", {})


# --- Integration ---


@pytest.mark.integration
def test_container_executes_snippet():
    # TC-023-10
    if not _docker_available():
        pytest.skip("Docker not available")
    executor = SandboxedToolExecutor({"echo": 'print("sandbox_ok")'})
    result = executor("echo", {})
    assert "sandbox_ok" in result


@pytest.mark.integration
def test_container_network_is_blocked():
    # TC-023-11
    if not _docker_available():
        pytest.skip("Docker not available")
    executor = SandboxedToolExecutor(
        {"net_test": "import urllib.request; urllib.request.urlopen('http://example.com', timeout=2)"}
    )
    with pytest.raises(RuntimeError):
        executor("net_test", {})


@pytest.mark.integration
def test_container_removed_after_execution():
    # TC-023-12
    if not _docker_available():
        pytest.skip("Docker not available")
    executor = SandboxedToolExecutor({"echo": 'print("cleanup_test")'})
    executor("echo", {})
    containers = subprocess.run(
        ["docker", "ps", "-a", "--format", "{{.Names}}"],
        capture_output=True,
        text=True,
    ).stdout
    assert "cleanup_test" not in containers
