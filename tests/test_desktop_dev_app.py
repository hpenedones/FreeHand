from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest


def test_desktop_dev_app_script():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is required for desktop dev-app tests")
    script = Path(__file__).with_name("desktop_dev_app.js")
    result = subprocess.run([node, str(script)], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr or result.stdout
