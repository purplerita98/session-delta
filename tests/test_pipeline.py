"""Tests fuer den Gesamtablauf: Pfade, Idempotenz, Verifikation, Recovery."""

from __future__ import annotations

import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import helpers as H
from sessiondelta import cli, fsio, journal as journal_mod, pipeline
from sessiondelta.errors import InputError, SessionDeltaError, VerificationError
from sessiondelta.pipeline import Options, analyze, apply


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sd-pipe-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.basis_dir = self.tmp / "basis"
        self.new_dir = self.tmp / "downloads"
        self.basis_dir.mkdir()
        self.new_dir.mkdir()
        self.baseline = self.basis_dir / "session.json"

    def make(self, old_msgs, new_msgs, *, first_run=False, rewrite_baseline=True, **options):
        if not first_run and rewrite_baseline:
            H.write(self.baseline, H.export(old_msgs))
        new_path = H.write(self.new_dir / "export.json", H.export(new_msgs))
        plan = analyze(self.baseline, new_path, Options(**options))
        return plan, apply(plan)

    def deltas(self):
        return sorted(p.name for p in self.basis_dir.glob("session.delta-v*.json"))


class TestFlow(Case):
    def test_basic_append(self):
        plan, result = self.make(H.convo(10), H.convo(10) + H.convo(3, start_id=300))
        self.assertEqual(result.counts["added"], 3)
        self.assertEqual(self.deltas(), ["session.delta-v001.json"])
        delta = json.loads((self.basis_dir / "session.delta-v001.json").read_text(encoding="utf-8"))
        self.assertEqual(delta["profile"], "audit")
        self.assertEqual(delta["message_count"], 3)
        self.assertEqual([m["id"] for m in delta["messages"]], [300, 301, 302])
        self.assertEqual(delta["delta"]["counts"]["added"], 3)
        self.assertTrue(delta["delta"]["baseline"]["sha256"])
        self.assertEqual(result.verified, ["bytes", "parse", "fingerprint", "counts", "inputs",
                                           "backup", "baseline_sha"])
        self.assertTrue(result.baseline_updated)
        self.assertEqual(json.loads(self.baseline.read_text(encoding="utf-8"))["message_count"], 13)
        self.assertTrue((self.basis_dir / "session.baseline-v001.json").exists())
        self.assertFalse((self.basis_dir / "session.delta-journal.json").exists())

    def test_rerun_with_identical_files_changes_nothing(self):
        self.make(H.convo(10), H.convo(12))
        before = H.snapshot(self.basis_dir)
        plan, result = self.make(H.convo(10), H.convo(12), rewrite_baseline=False)
        self.assertTrue(result.nothing_to_do)
        self.assertEqual(H.snapshot(self.basis_dir), before)

    def test_rerun_without_baseline_update_reuses_delta(self):
        plan, result = self.make(H.convo(10), H.convo(12), update_baseline=False)
        self.assertEqual(self.deltas(), ["session.delta-v001.json"])
        self.assertFalse(result.baseline_updated)
        before = H.snapshot(self.basis_dir)
        plan, result = self.make(H.convo(10), H.convo(12), rewrite_baseline=False,
                                 update_baseline=False)
        self.assertTrue(result.reused_delta)
        self.assertEqual(self.deltas(), ["session.delta-v001.json"])
        self.assertEqual(H.snapshot(self.basis_dir), before)

    def test_third_run_updates_baseline_with_reused_delta(self):
        self.make(H.convo(10), H.convo(12), update_baseline=False)
        plan, result = self.make(H.convo(10), H.convo(12), update_baseline=True)
        self.assertTrue(result.reused_delta)
        self.assertTrue(result.baseline_updated)
        self.assertEqual(self.deltas(), ["session.delta-v001.json"])

    def test_sequential_exports_version_deltas(self):
        self.make(H.convo(10), H.convo(12))
        self.make(H.convo(12), H.convo(15))
        self.make(H.convo(15), H.convo(17))
        self.assertEqual(self.deltas(),
                         ["session.delta-v001.json", "session.delta-v002.json", "session.delta-v003.json"])
        sizes = []
        for name in self.deltas():
            doc = json.loads((self.basis_dir / name).read_text(encoding="utf-8"))
            sizes.append(doc["message_count"])
        self.assertEqual(sizes, [2, 3, 2])
        self.assertEqual(json.loads(self.baseline.read_text(encoding="utf-8"))["message_count"], 17)
        self.assertEqual(len(list(self.basis_dir.glob("session.baseline-v*.json"))), 3)

    def test_changed_message_carries_new_content(self):
        old = H.convo(6)
        new = [dict(m) for m in old]
        new[2]["content"] = "korrigierter Text"
        new[2]["reasoning"] = new[2]["reasoning_content"] = "neue Begruendung"
        plan, result = self.make(old, new)
        self.assertEqual(result.counts["changed"], 1)
        delta = json.loads((self.basis_dir / "session.delta-v001.json").read_text(encoding="utf-8"))
        entry = delta["changed_messages"][0]
        self.assertEqual(entry["current"]["content"], "korrigierter Text")
        self.assertEqual(entry["previous"]["content"], old[2]["content"])
        self.assertIn("content", entry["changed_fields"])
        self.assertEqual(delta["messages"], [])

    def test_tool_result_change_is_transferred(self):
        old = [H.msg(1, "user", "lies"), H.msg(2, "tool", '{"ok": true}', tool_name="read_file")]
        new = [old[0], H.msg(2, "tool", '{"ok": false, "error": "x"}', tool_name="read_file")]
        plan, result = self.make(old, new)
        delta = json.loads((self.basis_dir / "session.delta-v001.json").read_text(encoding="utf-8"))
        self.assertEqual(delta["changed_messages"][0]["current"]["content"], '{"ok": false, "error": "x"}')

    def test_empty_baseline_takes_everything(self):
        H.write(self.basis_dir / "session.json", H.export([]))
        new_path = H.write(self.new_dir / "export.json", H.export(H.convo(5)))
        plan = analyze(self.baseline, new_path, Options())
        result = apply(plan)
        self.assertEqual(result.counts["added"], 5)
        self.assertTrue(result.baseline_updated)

    def test_first_run_without_baseline(self):
        new_path = H.write(self.new_dir / "export.json", H.export(H.convo(4)))
        plan = analyze(self.baseline, new_path, Options(first_run=True))
        result = apply(plan)
        self.assertEqual(result.counts["added"], 4)
        self.assertTrue(self.baseline.is_file())
        self.assertFalse((self.basis_dir / "session.baseline-v001.json").exists())

    def test_profiles_shrink_in_order(self):
        old = H.convo(6)
        new = old + [H.msg(70, "tool", '{"daten": "x" * 100}', tool_name="read_file"),
                     H.msg(71, "assistant", "kurz", reasoning="lang" * 50)]
        plan, _ = self.make(old, new)
        sizes = plan.sizes
        self.assertLess(sizes["compact"], sizes["audit"])
        self.assertLessEqual(sizes["audit"], sizes["full"])
        self.assertGreater(sizes["full"], 0)


class TestSafety(Case):
    def test_collision_out_equals_baseline(self):
        H.write(self.baseline, H.export(H.convo(3)))
        new_path = H.write(self.new_dir / "export.json", H.export(H.convo(4)))
        with self.assertRaises(InputError):
            analyze(self.baseline, new_path, Options(out=self.baseline))

    def test_collision_out_equals_new_export(self):
        H.write(self.baseline, H.export(H.convo(3)))
        new_path = H.write(self.new_dir / "export.json", H.export(H.convo(4)))
        with self.assertRaises(InputError):
            analyze(self.baseline, new_path, Options(out=new_path))

    def test_existing_out_is_refused(self):
        H.write(self.baseline, H.export(H.convo(3)))
        new_path = H.write(self.new_dir / "export.json", H.export(H.convo(4)))
        existing = H.write(self.tmp / "fest.json", {"alt": True})
        with self.assertRaises(InputError):
            analyze(self.baseline, new_path, Options(out=existing))
        self.assertEqual(json.loads(existing.read_text(encoding="utf-8")), {"alt": True})

    def test_duplicate_ids_block_baseline_update(self):
        old = H.convo(4)
        doubled = H.convo(4, start_id=200)
        doubled[1]["id"] = doubled[0]["id"]
        new = old + doubled
        plan, result = self.make(old, new)
        self.assertIsNotNone(result.blocked_reason)
        self.assertFalse(result.baseline_updated)
        self.assertEqual(json.loads(self.baseline.read_text(encoding="utf-8"))["message_count"], 4)
        self.assertTrue(self.deltas(), "Delta darf trotzdem geschrieben werden")

    def test_recycled_uids_only_warn(self):
        old = H.convo(4)
        doubled = H.convo(3, start_id=200)
        doubled[1]["message_uid"] = doubled[0]["message_uid"]
        plan, result = self.make(old, old + doubled)  # nur Zuwachs, kein Abgang
        self.assertIsNone(result.blocked_reason)
        self.assertTrue(any("message_uid" in w for w in plan.warnings))

    def test_session_mismatch_blocks_update(self):
        H.write(self.baseline, H.export(H.convo(4), session_id="A"))
        new_path = H.write(self.new_dir / "export.json", H.export(H.convo(6), session_id="B"))
        plan = analyze(self.baseline, new_path, Options())
        result = apply(plan)
        self.assertIn("verschiedenen Sitzungen", result.blocked_reason)
        self.assertFalse(result.baseline_updated)

    def test_shrinking_export_is_refused(self):
        H.write(self.baseline, H.export(H.convo(10)))
        new_path = H.write(self.new_dir / "export.json", H.export(H.convo(4)))
        with self.assertRaises(InputError):
            analyze(self.baseline, new_path, Options())

    def test_invalid_encoding_blocks_everything(self):
        H.write(self.baseline, H.export(H.convo(3)))
        bad = self.new_dir / "kaputt.json"
        bad.write_bytes('{"messages": [{"role": "user", "content": "Grüße"}]}'.encode("cp1252"))
        before = H.snapshot(self.basis_dir)
        with self.assertRaises(InputError):
            analyze(self.baseline, bad, Options())
        self.assertEqual(H.snapshot(self.basis_dir), before)

    def test_write_error_keeps_baseline_and_leaves_journal(self):
        H.write(self.baseline, H.export(H.convo(6)))
        original_sha = fsio.sha256_file(self.baseline)
        new_path = H.write(self.new_dir / "export.json", H.export(H.convo(9)))
        plan = analyze(self.baseline, new_path, Options())

        real_write = fsio.write_new_exclusive

        def flaky(path, data):
            if "delta-v" in path.name:
                raise OSError(28, "Kein Speicherplatz auf dem Geraet")
            return real_write(path, data)

        with mock.patch.object(pipeline.fsio, "write_new_exclusive", flaky):
            with self.assertRaises(OSError):
                apply(plan)

        self.assertEqual(fsio.sha256_file(self.baseline), original_sha)
        self.assertEqual(self.deltas(), [])
        journal_file = self.basis_dir / "session.delta-journal.json"
        self.assertTrue(journal_file.exists())
        self.assertEqual(json.loads(journal_file.read_text(encoding="utf-8"))["status"], "prepared")

        report = journal_mod.recover(journal_file)
        self.assertFalse(report.restored)
        self.assertFalse(journal_file.exists())
        self.assertEqual(fsio.sha256_file(self.baseline), original_sha)

    def test_verification_failure_prevents_baseline_update(self):
        H.write(self.baseline, H.export(H.convo(6)))
        original_sha = fsio.sha256_file(self.baseline)
        new_path = H.write(self.new_dir / "export.json", H.export(H.convo(8)))
        plan = analyze(self.baseline, new_path, Options())

        with mock.patch.object(pipeline, "verify_delta", side_effect=VerificationError("Testfehler")):
            with self.assertRaises(VerificationError):
                apply(plan)

        self.assertEqual(fsio.sha256_file(self.baseline), original_sha)
        self.assertTrue((self.basis_dir / "session.delta-journal.json").exists())
        self.assertFalse((self.basis_dir / "session.baseline-v001.json").exists())

    def test_orphan_journal_blocks_next_run_until_recovered(self):
        H.write(self.baseline, H.export(H.convo(6)))
        new_path = H.write(self.new_dir / "export.json", H.export(H.convo(8)))
        plan = analyze(self.baseline, new_path, Options())
        with mock.patch.object(pipeline, "verify_delta", side_effect=VerificationError("Testfehler")):
            with self.assertRaises(VerificationError):
                apply(plan)
        with self.assertRaises(InputError) as ctx:
            analyze(self.baseline, new_path, Options())
        self.assertIn("Verwaistes Journal", str(ctx.exception))
        journal_mod.recover(self.basis_dir / "session.delta-journal.json")
        analyze(self.baseline, new_path, Options())

    def test_recovery_restores_baseline_from_backup(self):
        H.write(self.baseline, H.export(H.convo(6)))
        new_path = H.write(self.new_dir / "export.json", H.export(H.convo(9)))
        plan = analyze(self.baseline, new_path, Options())

        journal = journal_mod.Journal.create(
            path=journal_mod.journal_path_for(self.baseline),
            baseline=self.baseline,
            baseline_sha=plan.baseline_sha or "",
            baseline_exists=True,
            new_export=new_path,
            new_sha=plan.new_sha,
            delta=plan.delta_path,
        )
        backup = self.basis_dir / "session.baseline-v001.json"
        fsio.copy_atomic(self.baseline, backup)
        journal.set("backup_written", baseline={**journal.data["baseline"], "backup": str(backup)})
        fsio.copy_atomic(new_path, self.baseline)
        journal.set("baseline_replaced")

        self.assertEqual(json.loads(self.baseline.read_text(encoding="utf-8"))["message_count"], 9)
        report = journal_mod.recover(journal.path)
        self.assertTrue(report.restored)
        self.assertEqual(json.loads(self.baseline.read_text(encoding="utf-8"))["message_count"], 6)
        self.assertFalse(journal.path.exists())

    def test_recovery_does_not_use_mismatched_backup(self):
        H.write(self.baseline, H.export(H.convo(6)))
        new_path = H.write(self.new_dir / "export.json", H.export(H.convo(9)))
        plan = analyze(self.baseline, new_path, Options())
        journal = journal_mod.Journal.create(
            path=journal_mod.journal_path_for(self.baseline),
            baseline=self.baseline,
            baseline_sha=plan.baseline_sha or "",
            baseline_exists=True,
            new_export=new_path,
            new_sha=plan.new_sha,
            delta=plan.delta_path,
        )
        wrong = H.write(self.basis_dir / "session.baseline-v001.json", H.export(H.convo(2)))
        journal.set("backup_written", baseline={**journal.data["baseline"], "backup": str(wrong)})
        fsio.copy_atomic(new_path, self.baseline)
        report = journal_mod.recover(journal.path)
        self.assertFalse(report.restored)
        self.assertEqual(json.loads(self.baseline.read_text(encoding="utf-8"))["message_count"], 9)


class TestTextAndCli(Case):
    def test_text_output_is_written_and_verified(self):
        plan, result = self.make(H.convo(4), H.convo(6), text=True)
        text_path = self.basis_dir / "session.delta-v001.md"
        self.assertEqual(result.text_path, text_path)
        content = text_path.read_text(encoding="utf-8")
        self.assertIn("Nachricht 104", content)
        self.assertNotIn("Nachricht 100", content)
        self.assertIn("text", result.verified)

    def test_existing_text_file_is_not_overwritten(self):
        H.write(self.baseline, H.export(H.convo(4)))
        new_path = H.write(self.new_dir / "export.json", H.export(H.convo(6)))
        target = self.tmp / "notiz.md"
        target.write_text("mein Text", encoding="utf-8")
        with self.assertRaises(InputError):
            analyze(self.baseline, new_path, Options(text=True, text_path=target))
        self.assertEqual(target.read_text(encoding="utf-8"), "mein Text")

    def test_cli_json_and_exit_codes(self):
        H.write(self.baseline, H.export(H.convo(4)))
        new_path = H.write(self.new_dir / "export.json", H.export(H.convo(6)))
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = cli.main([str(self.baseline), str(new_path), "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(buffer.getvalue())
        self.assertEqual(payload["counts"]["added"], 2)
        self.assertTrue(payload["baseline_updated"])

    def test_cli_returns_3_when_blocked(self):
        H.write(self.baseline, H.export(H.convo(4), session_id="A"))
        new_path = H.write(self.new_dir / "export.json", H.export(H.convo(6), session_id="B"))
        with redirect_stdout(io.StringIO()):
            code = cli.main([str(self.baseline), str(new_path), "--quiet"])
        self.assertEqual(code, 3)

    def test_cli_missing_file_returns_2(self):
        with redirect_stdout(io.StringIO()):
            code = cli.main([str(self.basis_dir / "fehlt.json"), str(self.new_dir / "x.json")])
        self.assertEqual(code, 2)

    def test_cli_first_run(self):
        new_path = H.write(self.new_dir / "export.json", H.export(H.convo(3)))
        with redirect_stdout(io.StringIO()):
            code = cli.main([str(self.baseline), str(new_path), "--first-run", "--quiet"])
        self.assertEqual(code, 0)
        self.assertTrue(self.baseline.exists())


class TestPathIndependence(Case):
    """Das Delta haengt nur vom Inhalt der gelesenen Dateien ab, nicht von Ablage oder Namen."""

    def test_delta_document_contains_no_paths(self):
        plan, _result = self.make(H.convo(10), H.convo(12))
        delta = json.loads(plan.delta_path.read_text(encoding="utf-8"))
        self.assertNotIn("file", delta["delta"]["baseline"])
        self.assertNotIn("file", delta["delta"]["new_export"])
        self.assertEqual(delta["delta"]["baseline"]["sha256"], plan.baseline_sha)
        self.assertEqual(delta["delta"]["new_export"]["sha256"], plan.new_sha)
        self.assertNotIn(str(self.tmp), json.dumps(delta, ensure_ascii=False))

    def test_same_content_at_other_path_gives_same_delta_payload(self):
        plan1, _result = self.make(H.convo(10), H.convo(12), update_baseline=False)
        other = self.tmp / "woanders"
        other.mkdir()
        base2 = H.write(other / "ganz_anders.json", H.export(H.convo(10)))
        new2 = H.write(other / "egal.json", H.export(H.convo(12)))
        plan2 = analyze(base2, new2, Options(update_baseline=False))
        self.assertEqual(plan2.fingerprint, plan1.fingerprint)
        self.assertEqual(pipeline.payload_fingerprint(plan2.delta_doc),
                         pipeline.payload_fingerprint(plan1.delta_doc))

    def test_existing_delta_reused_regardless_of_name_and_path(self):
        plan1, _result = self.make(H.convo(10), H.convo(12), update_baseline=False)
        fremd = self.basis_dir / "fremd.delta-v001.json"
        fremd.write_bytes(plan1.delta_path.read_bytes())
        plan1.delta_path.unlink()
        plan2 = analyze(self.baseline, self.new_dir / "export.json", Options())
        result2 = apply(plan2)
        self.assertTrue(result2.reused_delta)
        self.assertEqual(result2.delta_path, fremd)
        self.assertTrue(result2.baseline_updated)
        self.assertEqual(self.deltas(), [])

    def test_legacy_delta_with_file_fields_stays_reusable(self):
        plan1, _result = self.make(H.convo(10), H.convo(12), update_baseline=False)
        legacy = json.loads(plan1.delta_path.read_text(encoding="utf-8"))
        legacy["delta"]["baseline"]["file"] = "D:\\alt\\session.json"
        legacy["delta"]["new_export"]["file"] = "C:\\Users\\x\\Downloads\\export.json"
        plan1.delta_path.write_text(json.dumps(legacy, ensure_ascii=False, indent=2) + "\n",
                                    encoding="utf-8")
        plan2, result2 = self.make(H.convo(10), H.convo(12), rewrite_baseline=False)
        self.assertTrue(result2.reused_delta)
        self.assertTrue(result2.baseline_updated)


if __name__ == "__main__":
    unittest.main(verbosity=2)
