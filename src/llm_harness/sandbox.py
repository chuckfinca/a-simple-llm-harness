from __future__ import annotations

import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

from llm_harness.sandbox_spec import BUILD_CONTEXT_DIR, DEFAULT_SANDBOX, SandboxSpec
from llm_harness.types import SandboxFunc, SandboxResult

# The default spec's limit; kept here because callers import it.
TIMEOUT_SECONDS = DEFAULT_SANDBOX.timeout_seconds
CONTAINER_PREFIX = "lh-sandbox-"
# Images the code shows (show.py) are written here inside the container.
SHOWN_MOUNT = "/shown"
SHOWN_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}

DAEMON_WAIT_SECONDS = 90
DAEMON_POLL_INTERVAL = 2
MACOS_DOCKER_APP = Path("/Applications/Docker.app")

# Image names already checked or built, so a tool call doesn't ask Docker again.
_images_ready: set[str] = set()


def _daemon_reachable() -> bool:
    try:
        result = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return False
    return result.returncode == 0 and bool(result.stdout.strip())


def _try_launch_docker_macos() -> bool:
    """Best-effort start of Docker Desktop on macOS. False if unavailable."""
    if sys.platform != "darwin" or not MACOS_DOCKER_APP.exists():
        return False
    print(f"Docker daemon not reachable; launching {MACOS_DOCKER_APP.name}...")
    subprocess.run(["open", "-a", "Docker"], check=False, timeout=10)
    return True


def ensure_docker_daemon() -> None:
    """Block until the Docker daemon answers, launching Docker Desktop on
    macOS if needed. Raises RuntimeError on any other platform / runtime
    where we can't auto-launch and the daemon is down."""
    if _daemon_reachable():
        return
    if not _try_launch_docker_macos():
        raise RuntimeError(
            "Docker daemon is not reachable. Start Docker Desktop, Colima, "
            "OrbStack, or whichever runtime you use, then retry."
        )
    deadline = time.monotonic() + DAEMON_WAIT_SECONDS
    while time.monotonic() < deadline:
        if _daemon_reachable():
            return
        time.sleep(DAEMON_POLL_INTERVAL)
    raise RuntimeError(
        f"Docker daemon did not become reachable within {DAEMON_WAIT_SECONDS}s "
        f"after launching Docker Desktop."
    )


def ensure_sandbox_image(spec: SandboxSpec = DEFAULT_SANDBOX) -> None:
    image = spec.image_name
    if image in _images_ready:
        return

    ensure_docker_daemon()

    result = subprocess.run(
        ["docker", "images", "-q", image],
        capture_output=True,
        text=True,
        timeout=10,
    )
    if not result.stdout.strip():
        print(f"Building sandbox image ({image})...")
        subprocess.run(
            ["docker", "build", "-t", image, "-f", "-", str(BUILD_CONTEXT_DIR)],
            input=spec.dockerfile(),
            text=True,
            check=True,
            timeout=600,
        )
    _images_ready.add(image)


def _docker_run(
    spec: SandboxSpec,
    volumes: list[tuple[str, str]],
    writable_volumes: list[tuple[str, str]],
    command: list[str],
    *,
    timeout: int,
) -> subprocess.CompletedProcess[str]:
    container_name = f"{CONTAINER_PREFIX}{uuid.uuid4().hex[:12]}"
    volume_args = []
    for src, dest in volumes:
        volume_args += ["-v", f"{src}:{dest}:ro"]
    for src, dest in writable_volumes:
        volume_args += ["-v", f"{src}:{dest}"]

    try:
        return subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                f"--name={container_name}",
                # Minimal attack surface: no capabilities, no network, read-only fs
                "--cap-drop=ALL",
                "--network=none",
                "--read-only",
                "--tmpfs=/tmp:size=64m",
                f"--memory={spec.memory_mb}m",
                "--pids-limit=100",
                *volume_args,
                spec.image_name,
                *command,
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        subprocess.run(
            ["docker", "kill", container_name],
            capture_output=True,
            timeout=5,
        )
        raise


def run_python(
    code: str,
    *,
    workspace: Path | None = None,
    scratch_dir: Path | None = None,
    output_dir: Path | None = None,
    timeout: int | None = None,
    spec: SandboxSpec = DEFAULT_SANDBOX,
) -> SandboxResult:
    """Run ``code`` in a fresh container built from ``spec``; ``timeout``
    defaults to the spec's."""
    ensure_sandbox_image(spec)

    with tempfile.TemporaryDirectory() as tmpdir:
        script_path = Path(tmpdir) / "script.py"
        script_path.write_text(code)

        volumes: list[tuple[str, str]] = [
            (str(script_path), "/home/sandbox/script.py"),
        ]
        if workspace is not None:
            volumes.append((str(workspace), "/workspace"))

        writable_volumes: list[tuple[str, str]] = []
        if scratch_dir is not None:
            writable_volumes.append((str(scratch_dir), "/scratchpad"))
        if output_dir is not None:
            writable_volumes.append((str(output_dir), "/output"))
        shown_dir = Path(tmpdir) / "shown"
        shown_dir.mkdir()
        writable_volumes.append((str(shown_dir), SHOWN_MOUNT))

        try:
            result = _docker_run(
                spec,
                volumes=volumes,
                writable_volumes=writable_volumes,
                command=["python", "/home/sandbox/script.py"],
                timeout=timeout or spec.timeout_seconds,
            )
            return {
                "stdout": result.stdout,
                "stderr": result.stderr,
                "exit_code": result.returncode,
                "timed_out": False,
                "shown": _collect_shown(shown_dir),
            }
        except subprocess.TimeoutExpired:
            return {
                "stdout": "",
                "stderr": "Execution timed out.",
                "exit_code": -1,
                "timed_out": True,
            }


def _collect_shown(shown_dir: Path) -> list[tuple[str, bytes]]:
    return [
        (path.name, path.read_bytes())
        for path in sorted(shown_dir.iterdir())
        if path.is_file() and path.suffix.lower() in SHOWN_SUFFIXES
    ]


def docker_sandbox(spec: SandboxSpec) -> SandboxFunc:
    """A ``sandbox_fn`` for ``run_agent_loop`` that runs code in ``spec``'s image."""

    def run(
        code: str,
        *,
        workspace: Path | None = None,
        scratch_dir: Path | None = None,
        output_dir: Path | None = None,
    ) -> SandboxResult:
        return run_python(
            code,
            workspace=workspace,
            scratch_dir=scratch_dir,
            output_dir=output_dir,
            spec=spec,
        )

    return run
