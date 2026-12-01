# SPDX-FileCopyrightText: Copyright (C) 2026 OCUDU contributors
# SPDX-License-Identifier: BSD-3-Clause-Open-MPI

"""Runs the Node tests for scripts/lab_filter.js and checks it agrees with the Python rules it mirrors."""

from __future__ import annotations

import itertools
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import xunit_report as xr  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")


def test_node_tests_pass():
    files = [str(p) for p in sorted((REPO / "tests" / "js").glob("*.test.js"))]
    result = subprocess.run([NODE, "--test", *files], capture_output=True, text=True, check=False, cwd=REPO)

    assert files
    assert result.returncode == 0, result.stdout + result.stderr


def test_js_and_python_agree_on_the_status_of_a_feature():
    grid = list(itertools.product(range(6), repeat=3))
    script = (
        "const L = require('./scripts/lab_filter.js');"
        "const grid = JSON.parse(process.argv[1]);"
        "console.log(JSON.stringify(grid.map(([f, p, s]) => L.featureStatus(f, p, s))));"
    )

    result = subprocess.run(
        [NODE, "-e", script, json.dumps(grid)], capture_output=True, text=True, check=True, cwd=REPO
    )

    assert json.loads(result.stdout) == [xr._feature_status(f, p, s) for f, p, s in grid]
