"""Tests fuer Datei-Ebene, Schema/Profile und Vergleich."""

from __future__ import annotations

import json
import tempfile
import shutil
import unittest
from pathlib import Path

import helpers as H
from sessiondelta import fsio
from sessiondelta.compare import compare, content_signature
from sessiondelta.errors import InputError, SchemaError
from sessiondelta.schema import (compact_filter, empty_field_names, project_message,
                                 validate_export)


class TmpCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sd-core-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)


# --------------------------------------------------------------------------- #
class TestDecoding(TmpCase):
    def test_utf8_plain(self):
        path = self.tmp / "a.json"
        path.write_bytes('{"x": "Grüße"}'.encode("utf-8"))
        self.assertEqual(fsio.load_json(path)["x"], "Grüße")

    def test_utf8_bom(self):
        path = self.tmp / "b.json"
        path.write_bytes(b"\xef\xbb\xbf" + '{"x": "ä"}'.encode("utf-8"))
        self.assertEqual(fsio.load_json(path)["x"], "ä")

    def test_utf16(self):
        path = self.tmp / "c.json"
        path.write_bytes('{"x": "漢字"}'.encode("utf-16"))
        self.assertEqual(fsio.load_json(path)["x"], "漢字")

    def test_cp1252_is_rejected_not_replaced(self):
        path = self.tmp / "d.json"
        path.write_bytes('{"x": "Grüße"}'.encode("cp1252"))
        with self.assertRaises(InputError) as ctx:
            fsio.load_json(path)
        self.assertIn("kein gueltiges UTF-8", str(ctx.exception))

    def test_invalid_json_reports_position(self):
        path = self.tmp / "e.json"
        path.write_bytes(b'{"x": }')
        with self.assertRaises(InputError) as ctx:
            fsio.load_json(path)
        self.assertIn("Zeile", str(ctx.exception))


class TestWriting(TmpCase):
    def test_write_atomic_leaves_no_temp_files(self):
        target = self.tmp / "out.json"
        fsio.write_atomic(target, b'{"a": 1}')
        self.assertEqual(target.read_bytes(), b'{"a": 1}')
        self.assertEqual([p.name for p in self.tmp.iterdir()], ["out.json"])

    def test_write_atomic_replaces_completely(self):
        target = self.tmp / "out.json"
        fsio.write_atomic(target, b"x" * 100)
        fsio.write_atomic(target, b"y")
        self.assertEqual(target.read_bytes(), b"y")

    def test_versioned_names_increment_and_skip_gaps(self):
        first, n1 = fsio.next_versioned_path(self.tmp, "s", "delta")
        fsio.write_atomic(first, b"{}")
        second, n2 = fsio.next_versioned_path(self.tmp, "s", "delta")
        fsio.write_atomic(second, b"{}")
        self.assertEqual((n1, n2), (1, 2))
        self.assertEqual(second.name, "s.delta-v002.json")

    def test_collision_detected_for_identical_path(self):
        path = self.tmp / "same.json"
        with self.assertRaises(InputError):
            fsio.assert_no_collision({"Basis": path, "Delta": path})

    def test_collision_detected_case_insensitive(self):
        upper = self.tmp / "Same.JSON"
        lower = self.tmp / "same.json"
        with self.assertRaises(InputError):
            fsio.assert_no_collision({"Basis": upper, "Delta": lower})


# --------------------------------------------------------------------------- #
class TestSchema(unittest.TestCase):
    def test_real_shape_is_accepted(self):
        result = validate_export(H.export(H.convo(3)), "test")
        self.assertTrue(result.is_hermes)
        self.assertEqual(result.errors, [])

    def test_empty_baseline_is_accepted(self):
        result = validate_export(H.export([]), "test")
        self.assertEqual(result.errors, [])

    def test_missing_messages_is_error(self):
        result = validate_export({"session_id": "x"}, "test")
        self.assertTrue(result.errors)

    def test_bad_content_type_is_error(self):
        doc = H.export([{"id": 1, "role": "user", "content": 42, "timestamp": 1}])
        self.assertTrue(validate_export(doc, "test").errors)

    def test_uid_format_warning(self):
        message = H.convo(1)[0]
        message["message_uid"] = "zu-kurz"
        result = validate_export(H.export([message]), "test")
        self.assertEqual(result.errors, [])
        self.assertTrue(any("message_uid" in w for w in result.warnings))


class TestProfiles(unittest.TestCase):
    def setUp(self):
        self.message = H.msg(
            1, "assistant", "Antwort", tool_calls=[{"id": "t1", "function": {"name": "search_files"}}],
            reasoning="Denktext", extra_field="unbekannt",
        )
        self.message["codex_reasoning_items"] = [{"encrypted_content": "geheim"}]
        self.message["display_metadata"] = {"gateway_input_owner": "x"}
        self.message["platform_message_id"] = "abc"
        self.message["observed"] = 0

    def test_full_keeps_everything(self):
        out = project_message(self.message, "full", frozenset())
        self.assertEqual(out, self.message)

    def test_audit_drops_technical_and_keeps_unknown(self):
        out = project_message(self.message, "audit", frozenset())
        for dropped in ("codex_reasoning_items", "display_metadata"):
            self.assertNotIn(dropped, out)
        self.assertEqual(out["platform_message_id"], "abc", "Identifikator bleibt erhalten")
        self.assertEqual(out["observed"], 0, "0 ist ein gueltiger Wert")
        self.assertIn("tool_calls", out)
        self.assertEqual(out["content"], "Antwort")

    def test_audit_keeps_reasoning_content_only_when_different(self):
        equal = project_message(self.message, "audit", frozenset())
        self.assertNotIn("reasoning_content", equal)
        self.message["reasoning_content"] = "anderer Denktext"
        different = project_message(self.message, "audit", frozenset())
        self.assertEqual(different["reasoning_content"], "anderer Denktext")

    def test_audit_keeps_api_content_only_when_different(self):
        self.message["api_content"] = "Antwort"
        self.assertNotIn("api_content", project_message(self.message, "audit", frozenset()))
        self.message["api_content"] = "Antwort mit @file"
        self.assertIn("api_content", project_message(self.message, "audit", frozenset()))

    def test_compact_keeps_only_visible(self):
        out = project_message(self.message, "compact", frozenset())
        self.assertEqual(set(out), {"id", "role", "timestamp", "content"})
        self.assertFalse(compact_filter(H.msg(2, "tool", "ergebnis")))
        self.assertFalse(compact_filter(H.msg(3, "assistant", "   ")))
        self.assertTrue(compact_filter(H.msg(4, "user", "hallo")))

    def test_empty_fields_detected(self):
        messages = H.convo(2)
        empty = empty_field_names(messages)
        self.assertIn("tool_calls", empty)
        self.assertNotIn("content", empty)
        self.assertNotIn("role", empty)


# --------------------------------------------------------------------------- #
class TestCompare(unittest.TestCase):
    def test_append(self):
        old = H.convo(4)
        new = old + [H.msg(200, "assistant", "neu")]
        result = compare(old, new)
        self.assertEqual(result.key_mode, "id")
        self.assertEqual(len(result.added), 1)
        self.assertEqual(result.counts["changed"], 0)
        self.assertEqual(result.counts["unchanged"], 4)
        self.assertTrue(result.continuity_ok)

    def test_changed_content(self):
        old = H.convo(3)
        new = [dict(m) for m in old]
        new[1]["content"] = "geaenderter Text"
        result = compare(old, new)
        self.assertEqual(len(result.changed), 1)
        self.assertIn("content", result.changed[0][2])
        self.assertEqual(len(result.added), 0)

    def test_state_only_change_is_not_content_change(self):
        old = H.convo(3)
        new = [dict(m) for m in old]
        new[2]["active"] = 0
        new[2]["compacted"] = 1
        result = compare(old, new)
        self.assertEqual(len(result.changed), 0)
        self.assertEqual(len(result.metadata_changed), 1)
        self.assertEqual(sorted(result.metadata_changed[0][2]), ["active", "compacted"])

    def test_tool_call_change_counts_as_content(self):
        old = [H.msg(1, "assistant", "", tool_calls=[{"id": "a", "function": {"name": "read_file"}}])]
        new = [H.msg(1, "assistant", "", tool_calls=[{"id": "a", "function": {"name": "write_file"}}])]
        result = compare(old, new)
        self.assertEqual(len(result.changed), 1)
        self.assertIn("tool_calls", result.changed[0][2])

    def test_removed(self):
        old = H.convo(5)
        new = old[:2] + old[3:]
        result = compare(old, new)
        self.assertEqual(len(result.removed), 1)
        self.assertEqual(result.removed[0]["id"], old[2]["id"])

    def test_duplicate_ids_are_flagged_and_kept_separate(self):
        old = H.convo(3)
        new = [dict(m) for m in old] + [dict(old[1])]
        result = compare(old, new)
        self.assertTrue(result.duplicate_keys)
        self.assertEqual(len(result.added), 1)

    def test_unstable_ids_fall_back_to_content(self):
        old = H.convo(3)
        new = [dict(m) for m in old] + [H.msg(9, "user", "neu")]
        for message in old + new:
            message.pop("id", None)
            message["message_uid"] = None
        result = compare(old, new)
        self.assertEqual(result.key_mode, "content")
        self.assertTrue(result.ambiguous)
        self.assertEqual(len(result.added), 1)

    def test_partial_ids_use_uid(self):
        old = H.convo(3)
        new = [dict(m) for m in old] + [H.msg(99, "user", "neu")]
        old[0].pop("id")
        new[0].pop("id")
        result = compare(old, new)
        self.assertEqual(result.key_mode, "message_uid")
        self.assertEqual(len(result.added), 1)

    def test_continuity_violation_detected(self):
        old = H.convo(4)
        new = [old[3], old[2], old[1], old[0], H.msg(50, "user", "neu")]
        result = compare(old, new)
        self.assertFalse(result.continuity_ok)

    def test_compaction_detection(self):
        old = H.convo(4)
        replaced = H.msg(500, "tool", "[Duplicate tool output]", compacted=1,
                         uid_seed="m100")
        new = [old[1], old[2], old[3], replaced]
        result = compare(old, new)
        # gleiche message_uid, neue id: Zuordnung ueber die UID, Inhalt ersetzt
        self.assertEqual(result.key_mode, "message_uid")
        self.assertTrue(result.id_unstable)
        self.assertEqual(len(result.changed), 1)
        self.assertEqual(len(result.removed), 0)
        self.assertTrue(result.compaction_detected)

    def test_signature_ignores_bookkeeping_fields(self):
        message = H.convo(1)[0]
        other = dict(message)
        other["observed"] = 0
        other["timestamp"] = message["timestamp"] + 5
        self.assertEqual(content_signature(message), content_signature(other))


if __name__ == "__main__":
    unittest.main(verbosity=2)
