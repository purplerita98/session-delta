"""Regressionstests fuer die von der unabhaengigen Pruefung gefundenen Fehler.

Jeder Test beschreibt einen konkreten Fehlerzustand. Sie waren vor der
Korrektur rot und sind es danach hoffentlich nicht mehr.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

import helpers as H
from sessiondelta import fsio, pipeline
from sessiondelta.errors import BusyError, SessionDeltaError, VerificationError
from sessiondelta.pipeline import Options, analyze, apply

MARKER = "[Duplicate tool output — same content as a more recent call]"


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sd-reg-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.basis = self.tmp / "basis"
        self.neu = self.tmp / "downloads"
        self.basis.mkdir()
        self.neu.mkdir()
        self.baseline = self.basis / "session.json"

    def write_new(self, messages, **kwargs):
        return H.write(self.neu / "export.json", H.export(messages, **kwargs))

    def delta_doc(self, name="session.delta-v001.json"):
        return json.loads((self.basis / name).read_text(encoding="utf-8"))

    def deltas(self):
        return sorted(p.name for p in self.basis.glob("session.delta-v*.json"))


# --------------------------------------------------------------------------- #
class TestReusedDeltaIntegrity(Case):
    """P0.1 - Fingerprint darf nicht als Integritaetsnachweis genuegen."""

    def test_tampered_delta_with_same_fingerprint_is_rejected(self):
        old, new = H.convo(6), H.convo(8)
        H.write(self.baseline, H.export(old))
        new_path = self.write_new(new)
        apply(analyze(self.baseline, new_path, Options(update_baseline=False)))

        path = self.basis / "session.delta-v001.json"
        content = json.loads(path.read_text(encoding="utf-8"))
        self.assertTrue(content["messages"], "Test braucht ein nichtleeres Delta")
        content["messages"][0]["content"] = "manipuliert, Fingerprint unveraendert"
        path.write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
        before_baseline = fsio.sha256_file(self.baseline)

        with self.assertRaises(SessionDeltaError):
            apply(analyze(self.baseline, new_path, Options()))

        self.assertEqual(fsio.sha256_file(self.baseline), before_baseline)
        self.assertEqual(self.deltas(), ["session.delta-v001.json"])

    def test_untouched_reused_delta_is_still_accepted(self):
        old, new = H.convo(6), H.convo(8)
        H.write(self.baseline, H.export(old))
        new_path = self.write_new(new)
        apply(analyze(self.baseline, new_path, Options(update_baseline=False)))
        result = apply(analyze(self.baseline, new_path, Options(update_baseline=False)))
        self.assertTrue(result.reused_delta)
        self.assertEqual(self.deltas(), ["session.delta-v001.json"])


# --------------------------------------------------------------------------- #
class TestIdentityConflicts(Case):
    """P0.2 - instabile numerische IDs ueber message_uid erkennen."""

    def test_single_changed_id_is_resolved_via_uid(self):
        old = H.convo(6)
        new = [dict(m) for m in old]
        new[2]["id"] = 999_002
        H.write(self.baseline, H.export(old))
        new_path = self.write_new(new)
        plan = analyze(self.baseline, new_path, Options())
        result = apply(plan)

        self.assertTrue(plan.comparison.id_unstable, "ID-Wechsel muss erkannt werden")
        self.assertEqual(plan.comparison.key_mode, "message_uid")
        self.assertEqual(result.counts["added"], 0)
        self.assertEqual(result.counts["removed"], 0)
        self.assertTrue(result.baseline_updated)
        self.assertTrue(any("id" in w.lower() for w in plan.warnings))

    def test_unresolvable_conflict_blocks_baseline_update(self):
        old = H.convo(5)
        new = [dict(m) for m in old]
        new[2]["id"] = 555_002
        # UID mehrfach -> Recycling, keine eindeutige Zuordnung moeglich
        new[1]["message_uid"] = new[0]["message_uid"]
        old[1]["message_uid"] = old[0]["message_uid"]
        H.write(self.baseline, H.export(old))
        new_path = self.write_new(new)
        plan = analyze(self.baseline, new_path, Options())
        result = apply(plan)

        self.assertTrue(plan.comparison.identity_conflict)
        self.assertIsNotNone(result.blocked_reason)
        self.assertFalse(result.baseline_updated)
        self.assertEqual(json.loads(self.baseline.read_text(encoding="utf-8"))["message_count"], 5)

    def test_changed_id_without_uid_blocks(self):
        old = H.convo(4)
        new = [dict(m) for m in old]
        new[1]["id"] = 777
        for message in old + new:
            message["message_uid"] = None
        H.write(self.baseline, H.export(old))
        new_path = self.write_new(new)
        plan = analyze(self.baseline, new_path, Options())
        result = apply(plan)
        self.assertFalse(result.baseline_updated)
        self.assertIsNotNone(result.blocked_reason)


# --------------------------------------------------------------------------- #
class TestConcurrency(Case):
    """P0.3 - Sperre gegen parallele Transaktionen, kein Ueberschreiben."""

    def test_second_instance_is_refused(self):
        H.write(self.baseline, H.export(H.convo(5)))
        new_path = self.write_new(H.convo(7))
        plan = analyze(self.baseline, new_path, Options())
        lock_path = self.basis / "session.delta-lock"
        with fsio.file_lock(lock_path):
            with self.assertRaises(BusyError):
                apply(plan)
        self.assertEqual(self.deltas(), [])
        self.assertEqual(json.loads(self.baseline.read_text(encoding="utf-8"))["message_count"], 5)

    def test_foreign_file_at_planned_path_is_not_overwritten(self):
        H.write(self.baseline, H.export(H.convo(5)))
        new_path = self.write_new(H.convo(7))
        plan = analyze(self.baseline, new_path, Options())
        decoy = self.basis / plan.delta_path.name
        decoy.write_text('{"fremd": true}', encoding="utf-8")
        result = apply(plan)

        self.assertEqual(json.loads(decoy.read_text(encoding="utf-8")), {"fremd": True})
        self.assertNotEqual(result.delta_path.name, decoy.name)
        self.assertTrue(result.delta_path.exists())
        self.assertEqual(len(self.deltas()), 2)


# --------------------------------------------------------------------------- #
class TestInputRecheck(Case):
    """P0.4 - Eingaben unmittelbar vor der Uebernahme erneut pruefen."""

    def test_changed_new_export_aborts_before_writing(self):
        H.write(self.baseline, H.export(H.convo(5)))
        new_path = self.write_new(H.convo(7))
        plan = analyze(self.baseline, new_path, Options())

        changed = H.export(H.convo(7) + H.convo(2, start_id=300))
        H.write(new_path, changed)

        with self.assertRaises(VerificationError):
            apply(plan)
        self.assertEqual(self.deltas(), [])
        self.assertEqual(json.loads(self.baseline.read_text(encoding="utf-8"))["message_count"], 5)

    def test_changed_baseline_aborts(self):
        H.write(self.baseline, H.export(H.convo(5)))
        new_path = self.write_new(H.convo(7))
        plan = analyze(self.baseline, new_path, Options())
        H.write(self.baseline, H.export(H.convo(5) + [H.msg(66, "user", "fremd")]))

        with self.assertRaises(VerificationError):
            apply(plan)
        self.assertEqual(json.loads(self.baseline.read_text(encoding="utf-8"))["message_count"], 6)


# --------------------------------------------------------------------------- #
class TestCompleteness(Case):
    """P1.5-P1.9 - Vollstaendigkeit und Reduktion."""

    def test_metadata_changes_are_transferred_with_values(self):
        old = H.convo(5)
        new = [dict(m) for m in old]
        new[2]["active"] = 0
        new[2]["compacted"] = 1
        H.write(self.baseline, H.export(old))
        new_path = self.write_new(new)
        result = apply(analyze(self.baseline, new_path, Options()))

        doc = self.delta_doc()
        entry = doc["metadata_changed_messages"][0]
        self.assertEqual(entry["id"], old[2]["id"])
        self.assertEqual(entry["message_uid"], old[2]["message_uid"])
        self.assertEqual(entry["fields"]["active"], {"old": 1, "new": 0})
        self.assertEqual(entry["fields"]["compacted"], {"old": 0, "new": 1})
        self.assertEqual(result.counts["metadata_changed"], 1)
        self.assertTrue(result.baseline_updated)

    def test_zero_and_false_survive_audit(self):
        message = H.msg(10, "assistant", "Antwort", compacted=0, active=0)
        message["custom_flag"] = False
        message["custom_count"] = 0
        out = __import__("sessiondelta.schema", fromlist=["project_message"]).project_message(
            message, "audit", frozenset())
        self.assertIn("compacted", out)
        self.assertEqual(out["compacted"], 0)
        self.assertEqual(out["active"], 0)
        self.assertIs(out["custom_flag"], False)
        self.assertEqual(out["custom_count"], 0)

    def test_reasoning_details_only_dropped_when_identical(self):
        from sessiondelta.schema import project_message

        same = H.msg(11, "assistant", "x", reasoning="Denktext")
        same["reasoning_details"] = json.dumps([{"type": "reasoning.text", "text": "Denktext"}])
        other = H.msg(12, "assistant", "x", reasoning="Denktext")
        other["reasoning_details"] = json.dumps([{"type": "reasoning.text", "text": "Etwas anderes"}])
        encrypted = H.msg(13, "assistant", "x", reasoning="Denktext")
        encrypted["reasoning_details"] = json.dumps(
            [{"type": "reasoning.encrypted", "encrypted_content": "abc"}] + [
                {"type": "reasoning.text", "text": "Denktext"}])

        self.assertNotIn("reasoning_details", project_message(same, "audit", frozenset()))
        self.assertIn("reasoning_details", project_message(other, "audit", frozenset()))
        self.assertIn("reasoning_details", project_message(encrypted, "audit", frozenset()))

    def test_display_metadata_with_content_is_kept(self):
        from sessiondelta.schema import project_message

        routing_only = H.msg(20, "assistant", "x")
        routing_only["display_metadata"] = {"gateway_input_owner": "a", "submission_id": "b"}
        informative = H.msg(21, "assistant", "x")
        informative["display_metadata"] = {"reasoning_tokens": 42, "display_text": "sichtbar"}

        self.assertNotIn("display_metadata", project_message(routing_only, "audit", frozenset()))
        kept = project_message(informative, "audit", frozenset())
        self.assertIn("display_metadata", kept)
        self.assertEqual(kept["display_metadata"]["reasoning_tokens"], 42)

    def test_identifiers_are_kept(self):
        from sessiondelta.schema import project_message

        message = H.msg(22, "tool", "ergebnis", tool_name="read_file")
        message["platform_message_id"] = "telegram-4711"
        out = project_message(message, "audit", frozenset())
        self.assertEqual(out["platform_message_id"], "telegram-4711")

    def test_compact_filters_changed_and_removed_consistently(self):
        old = [H.msg(1, "user", "frage"), H.msg(2, "tool", "alt", tool_name="read_file"),
               H.msg(3, "assistant", "antwort")]
        new = [H.msg(1, "user", "frage"), H.msg(2, "tool", "neu", tool_name="read_file"),
               H.msg(3, "assistant", "antwort")]
        H.write(self.baseline, H.export(old))
        new_path = self.write_new(new)
        plan = analyze(self.baseline, new_path, Options(profile="compact"))
        apply(plan)
        doc = self.delta_doc()
        roles = {entry["current"]["role"] for entry in doc["changed_messages"]}
        self.assertNotIn("tool", roles, "Tool-Nachricht darf im Compact-Delta nicht auftauchen")

        # entfernte Tool-Nachricht ebenfalls ausgefiltert
        new2 = [old[0], old[2]]
        H.write(self.baseline, H.export(old))
        new_path2 = self.write_new(new2)
        plan2 = analyze(self.baseline, new_path2, Options(profile="compact", allow_shrink=True))
        apply(plan2)
        doc2 = self.delta_doc("session.delta-v002.json")
        self.assertEqual(doc2["removed_messages"], [])

    def test_tool_summary_marker_is_reported_separately(self):
        old = [H.msg(1, "user", "lies"), H.msg(2, "tool", '{"inhalt": "gross"}', tool_name="read_file")]
        new = [H.msg(1, "user", "lies"), H.msg(2, "tool", MARKER, tool_name="read_file")]
        H.write(self.baseline, H.export(old))
        new_path = self.write_new(new)
        apply(analyze(self.baseline, new_path, Options()))

        doc = self.delta_doc()
        self.assertEqual(doc["tool_summary"]["replaced"], 1)
        entry = doc["changed_messages"][0]
        self.assertEqual(entry["reason"], "tool_output_replaced_by_marker")
        self.assertIn("nicht rekonstruier", " ".join(doc["delta"]["warnings"]).lower())

    def test_only_exported_at_changed_is_noop(self):
        messages = H.convo(5)
        H.write(self.baseline, H.export(messages, exported_at="2026-11-26T00:00:00Z"))
        new_path = H.write(self.neu / "export.json",
                           H.export(messages, exported_at="2026-11-26T03:00:00Z"))
        before = H.snapshot(self.basis)
        plan = analyze(self.baseline, new_path, Options())
        result = apply(plan)
        self.assertTrue(result.nothing_to_do)
        self.assertEqual(H.snapshot(self.basis), before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
