from __future__ import annotations

import json
from pathlib import Path

from llm_harness.sandbox import run_python
from llm_harness.tools import MAX_OUTPUT_CHARS, execute_tool


class TestSandboxIsolation:
    def test_network_blocked(self) -> None:
        code = (
            "import urllib.request\n"
            "try:\n"
            "    urllib.request.urlopen('http://1.1.1.1', timeout=2)\n"
            "    print('CONNECTED')\n"
            "except Exception as e:\n"
            "    print('BLOCKED', type(e).__name__)\n"
        )
        result = run_python(code)
        assert "BLOCKED" in result["stdout"]
        assert "CONNECTED" not in result["stdout"]

    def test_cannot_read_host_filesystem(self) -> None:
        code = (
            "import os\n"
            "try:\n"
            "    contents = os.listdir('/Users')\n"
            "    print('VISIBLE', contents)\n"
            "except Exception as e:\n"
            "    print('DENIED', type(e).__name__)\n"
        )
        result = run_python(code)
        assert "DENIED" in result["stdout"] or result["stdout"].strip() == "VISIBLE []"

    def test_filesystem_is_read_only(self) -> None:
        code = (
            "try:\n"
            "    open('/home/sandbox/test.txt', 'w').write('hack')\n"
            "    print('WRITABLE')\n"
            "except Exception as e:\n"
            "    print('READ_ONLY', type(e).__name__)\n"
        )
        result = run_python(code)
        assert "READ_ONLY" in result["stdout"]
        assert "WRITABLE" not in result["stdout"]


class TestTimeout:
    def test_infinite_loop_is_killed(self) -> None:
        code = "while True: pass"
        result = run_python(code, timeout=3)
        assert result["timed_out"] is True
        assert result["exit_code"] == -1


class TestOutputTruncation:
    def test_large_output_is_truncated(self) -> None:
        code = f"print('x' * {MAX_OUTPUT_CHARS * 3})"
        result = json.loads(
            execute_tool("run_python", json.dumps({"code": code}))
        )
        assert result["exit_code"] == 0
        assert "omitted" in result["stdout"]
        assert len(result["stdout"]) < MAX_OUTPUT_CHARS * 2


class TestOutputDir:
    def test_output_dir_is_writable_and_kept(self, tmp_path: Path) -> None:
        code = "open('/output/result.txt', 'w').write('kept')\nprint('ok')"
        result = run_python(code, output_dir=tmp_path)
        assert result["exit_code"] == 0
        assert (tmp_path / "result.txt").read_text() == "kept"

    def test_pillow_is_available(self) -> None:
        result = run_python("import PIL; print('PIL', PIL.__version__)")
        assert result["exit_code"] == 0
        assert "PIL" in result["stdout"]
