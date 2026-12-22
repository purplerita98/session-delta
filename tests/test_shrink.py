"""Einzel-Export kuerchen: full > audit > compact mit nur einer Datei, ohne Delta."""

from __future__ import annotations

import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import helpers as H
from sessiondelta import cli, shrink
from sessiondelta.errors import InputError
from sessiondelta.fsio import load_json, sha256_file
from sessiondelta.schema import validate_export


def mixed_messages() -> list[dict]:
    messages = H.convo(4)
    messages.append(H.msg(104, "system", "Systemvorgabe"))
    messages.append(H.msg(105, "tool", "Werkzeugausgabe", tool_name="shell", tool_call_id="call-1"))
    messages.append(H.msg(106, "assistant", "   "))
    messages.append(H.msg(107, "assistant", "Antwort mit Denken", reasoning="Gedankengang"))
    return messages


class TestShrinkCore(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sd-shrink-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.src = H.write(self.tmp / "session.json", H.export(mixed_messages()))

    def test_compact_keeps_only_visible_text_and_leaves_original_untouched(self):
        before = H.snapshot(self.tmp)
        result = shrink.shrink_export(self.src, "compact")
        self.assertEqual(result.out_path.name, "session.compact-v001.json")
        self.assertNotIn("delta", result.out_path.name)
        after = H.snapshot(self.tmp)
        self.assertEqual(after[self.src.name], before[self.src.name])
        doc = load_json(result.out_path)
        self.assertEqual(doc["profile"], "compact")
        self.assertEqual(doc["message_count"], len(doc["messages"]))
        self.assertEqual(doc["exported_at"], "2026-11-26T00:00:00.000Z")
        self.assertEqual(doc["session_id"], "local-test")
        self.assertEqual(doc["title"], "Test")
        self.assertTrue(all(set(m) <= {"id", "role", "timestamp", "content"} for m in doc["messages"]))
        self.assertEqual([m["id"] for m in doc["messages"]], [100, 101, 102, 103, 107])

    def test_audit_keeps_all_messages_and_only_drops_belegbar_leeres(self):
        result = shrink.shrink_export(self.src, "audit")
        self.assertEqual(result.out_path.name, "session.audit-v001.json")
        doc = load_json(result.out_path)
        self.assertEqual(doc["profile"], "audit")
        self.assertEqual([m["id"] for m in doc["messages"]], [m["id"] for m in mixed_messages()])
        self.assertEqual(doc["message_count"], len(mixed_messages()))
        for message in doc["messages"]:
            self.assertNotIn("session_id", message)
            self.assertNotIn("reasoning_content", message)
        by_id = {m["id"]: m for m in doc["messages"]}
        self.assertEqual(by_id[105]["tool_name"], "shell")
        self.assertEqual(by_id[105]["tool_call_id"], "call-1")
        self.assertEqual(by_id[107]["reasoning"], "Gedankengang")
        self.assertNotIn("tool_call_id", by_id[100])
        self.assertEqual(by_id[100]["compacted"], 0)
        self.assertEqual(by_id[100]["active"], 1)

    def test_full_audit_compact_chain_matches_direct_compact(self):
        audit = shrink.shrink_export(self.src, "audit")
        chained = shrink.shrink_export(audit.out_path, "compact")
        self.assertEqual(chained.out_path.name, "session.compact-v001.json")
        direct_src = H.write(self.tmp / "direkt.json", H.export(mixed_messages()))
        direct = shrink.shrink_export(direct_src, "compact")
        chained_doc = load_json(chained.out_path)
        direct_doc = load_json(direct.out_path)
        self.assertEqual(chained_doc["messages"], direct_doc["messages"])
        self.assertEqual(chained_doc["message_count"], direct_doc["message_count"])

    def test_full_profile_is_rejected(self):
        with self.assertRaises(InputError):
            shrink.shrink_export(self.src, "full")
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["session.json"])

    def test_warning_is_reported(self):
        result = shrink.shrink_export(self.src, "compact")
        self.assertTrue(result.warnings)
        self.assertIn("kein Delta", result.warnings[0])
        self.assertIn("Original", result.warnings[0])

    def test_second_run_reuses_identical_export(self):
        first = shrink.shrink_export(self.src, "compact")
        self.assertFalse(first.reused)
        snap = H.snapshot(self.tmp)
        second = shrink.shrink_export(self.src, "compact")
        self.assertTrue(second.reused)
        self.assertEqual(second.out_path, first.out_path)
        self.assertEqual(H.snapshot(self.tmp), snap)

    def test_out_path_never_overwrites(self):
        target = self.tmp / "ziel.json"
        shrink.shrink_export(self.src, "compact", out=target)
        with self.assertRaises(InputError):
            shrink.shrink_export(self.src, "compact", out=target)
        with self.assertRaises(InputError):
            shrink.shrink_export(self.src, "compact", out=self.src)

    def test_provenance_is_content_only(self):
        result = shrink.shrink_export(self.src, "compact")
        doc = load_json(result.out_path)
        self.assertEqual(doc["derived_from"]["source_sha256"], sha256_file(self.src))
        self.assertNotIn(str(self.tmp), json.dumps(doc, ensure_ascii=False))
        warnings = validate_export(doc, "gekuerzt").warnings
        self.assertFalse(any(w.startswith("unbekannte Top-Level-Felder") for w in warnings))
        self.assertEqual(validate_export(doc, "gekuerzt").errors, [])


class TestShrinkCli(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sd-shrinkcli-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.src = H.write(self.tmp / "session.json", H.export(mixed_messages()))

    def _run(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_cli_single_export_json_and_stderr_warning(self):
        before = H.snapshot(self.tmp)
        code, out, err = self._run([str(self.src), "--profile", "compact", "--json", "--no-pause"])
        self.assertEqual(code, 0)
        self.assertIn("kein Delta", err)
        payload = json.loads(out)
        self.assertEqual(payload["mode"], "shrink")
        self.assertEqual(payload["profile"], "compact")
        self.assertEqual(Path(payload["out"]).name, "session.compact-v001.json")
        self.assertIn("kein Delta", payload["warning"])
        self.assertEqual(H.snapshot(self.tmp)[self.src.name], before[self.src.name])
        doc = load_json(Path(payload["out"]))
        self.assertEqual(doc["profile"], "compact")
        self.assertEqual(doc["message_count"], len(doc["messages"]))
        self.assertEqual(payload["messages_after"], len(doc["messages"]))

    def test_cli_single_export_human_output(self):
        code, out, err = self._run([str(self.src), "--profile", "audit", "--no-pause"])
        self.assertEqual(code, 0)
        self.assertIn("Einzel-Export", out)
        self.assertIn("session.audit-v001.json", out)
        self.assertIn("HINWEIS", out)
        self.assertIn("kein Delta", err)

    def test_cli_rejects_full_profile_for_single_export(self):
        code, out, err = self._run([str(self.src), "--profile", "full", "--no-pause"])
        self.assertEqual(code, 2)
        self.assertIn("full", err)
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["session.json"])

    def test_cli_rejects_comparison_only_flags(self):
        code, out, err = self._run([str(self.src), "--profile", "compact", "--no-baseline-update"])
        self.assertEqual(code, 2)
        self.assertIn("--no-baseline-update", err)
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["session.json"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
