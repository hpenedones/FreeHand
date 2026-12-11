"""Quick Capture floating bar tests use real Electron helper/preload/main code with mocked Electron."""
from pathlib import Path
import shutil
import subprocess

import pytest


def test_desktop_quick_capture():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is not installed")
    script = Path(__file__).with_name("desktop_capture.js")
    result = subprocess.run([node, str(script)], capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == "ok\n"
