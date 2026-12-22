"""Prueft die Werkzeuge in _tools/ und die Testdaten-Konfiguration.

Kein Werkzeug und kein Test haelt einen Standard-Datenordner: die Quelle der
echten Exporte wird immer ausdruecklich genannt (measure.py: Positionsargument,
Tests: SESSIONDELTA_REAL_DIR).
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import helpers as H

ROOT = Path(__file__).resolve().parents[1]


def load_measure():
    spec = importlib.util.spec_from_file_location("sd_measure", ROOT / "_tools" / "measure.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestMeasureTool(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sd-measure-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.measure = load_measure()

    def test_source_is_required(self):
        with self.assertRaises(SystemExit) as ctx, redirect_stderr(io.StringIO()):
            self.measure.main([])
        self.assertEqual(ctx.exception.code, 2)
        with self.assertRaises(SystemExit) as ctx, redirect_stderr(io.StringIO()):
            self.measure.main([str(self.tmp / "gibt_es_nicht")])
        self.assertEqual(ctx.exception.code, 2)

    def test_measures_explicit_source_folder(self):
        H.write(self.tmp / "a.json", H.export(H.convo(6)))
        H.write(self.tmp / "b.json", H.export(H.convo(9)))
        out_json = self.tmp / "messung.json"
        out_md = self.tmp / "messung.md"
        with redirect_stdout(io.StringIO()):
            code = self.measure.main([str(self.tmp), "--json", str(out_json), "--md", str(out_md)])
        self.assertEqual(code, 0)
        rows = json.loads(out_json.read_text(encoding="utf-8"))["rows"]
        self.assertEqual(len(rows), 1)
        self.assertIn(str(self.tmp), out_md.read_text(encoding="utf-8"))


class TestRealDataConfig(unittest.TestCase):
    def _probe(self, env):
        probe = ("import sys; sys.path.insert(0, sys.argv[1]); import helpers; "
                 "print(helpers.REAL_DIR)")
        result = subprocess.run([sys.executable, "-B", "-c", probe, str(ROOT / "tests")],
                                capture_output=True, text=True, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def test_helpers_real_dir_is_none_without_parameter(self):
        env = {key: value for key, value in os.environ.items() if key != "SESSIONDELTA_REAL_DIR"}
        self.assertEqual(self._probe(env), "None")

    def test_helpers_real_dir_comes_from_parameter(self):
        tmp = Path(tempfile.mkdtemp(prefix="sd-realcfg-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        env = dict(os.environ, SESSIONDELTA_REAL_DIR=str(tmp))
        self.assertEqual(self._probe(env), str(tmp))


if __name__ == "__main__":
    unittest.main(verbosity=2)
