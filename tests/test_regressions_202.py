"""Regressionstests fuer die Punkte 1-5 der zweiten unabhaengigen Pruefung."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

import helpers as H
from sessiondelta import fsio, pipeline
from sessiondelta.compare import is_tool_summary_marker
from sessiondelta.pipeline import Options, analyze, apply
from sessiondelta.schema import codex_items_are_encrypted, project_message

PLACEHOLDERS = [
    ("[read_file] read D:/Open-Webui/x.py from line 1 (14,963 chars)", "read_file",
     "[read_file] read D:/pfad/datei.py from line 1 (14,963 chars)"),
    ("[execute_code] `import os` (1 lines output)", "execute_code",
     "[execute_code] `print(1)` (1 lines output)"),
    ("[tool_call] calls=[{'arguments': {'x': 1}}] (2,197 chars result)", "tool_call",
     "[tool_call] calls=[{'arguments': {}}] (2,197 chars result)"),
    ("[tool_describe] names=['computer_use'] (5,826 chars result)", "tool_describe",
     "[tool_describe] names=['x'] (5,826 chars result)"),
    ("[terminal] ran `ls` -> exit 0, 1 lines output", "terminal",
     "[terminal] ran `pwd` -> exit 0, 1 lines output"),
    ("[search_files] files search for '*' in D:/x -> 34 matches", "search_files",
     "[search_files] files search for 'a' in D:/x -> 3 matches"),
    ("[write_file] wrote to D:/x (11 lines)", "write_file",
     "[write_file] wrote to D:/y (2 lines)"),
    ("[vision_analyze] 'Frage' (6,184 chars)", "vision_analyze",
     "[vision_analyze] 'Frage' (6,184 chars)"),
]


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sd-reg2-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.basis = self.tmp / "basis"
        self.neu = self.tmp / "downloads"
        self.basis.mkdir()
        self.neu.mkdir()
        self.baseline = self.basis / "session.json"

    def write_new(self, messages, **kwargs):
        return H.write(self.neu / "export.json", H.export(messages, **kwargs))

    def delta(self, name="session.delta-v001.json"):
        path = self.basis / name
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


class TestPlaceholders(Case):
    """Punkt 1: Platzhalter aller beobachteten Werkzeuge, ohne Fehltreffer."""

    def test_all_observed_placeholders_detected(self):
        for _sample, tool, text in PLACEHOLDERS:
            with self.subTest(tool=tool):
                self.assertTrue(is_tool_summary_marker(text, tool))

    def test_duplicate_marker_detected(self):
        self.assertTrue(is_tool_summary_marker(
            "[Duplicate tool output — same content as a more recent call]"))

    def test_regular_results_are_not_markers(self):
        regular = [
            '{"content": "1|abc", "truncated": false}',
            "Datei gelesen: 42 Zeilen, keine Auffaelligkeiten (siehe unten)",
            "Zeile [1] (3 chars)",
            "[info] Text ohne Groessenangabe",
            "Mehrzeilig [read_file] read x (14,963 chars)\nzweite Zeile",
        ]
        for text in regular:
            with self.subTest(text=text[:40]):
                self.assertFalse(is_tool_summary_marker(text))

    def test_mismatched_tool_name_is_not_a_marker(self):
        self.assertFalse(is_tool_summary_marker(
            "[read_file] read D:/x.py from line 1 (14,963 chars)", "write_file"))

    def test_generic_tool_call_marker_matches_any_tool(self):
        self.assertTrue(is_tool_summary_marker(
            "[tool_call] calls=[{'arguments': {'image_url': 'C:/x'}}] (2,197 chars result)",
            "vision_analyze"))

    def test_replacement_is_reported_in_delta(self):
        old = [H.msg(1, "user", "lies die Datei"),
               H.msg(2, "tool", "x" * 4286, tool_name="read_file")]
        new = [H.msg(1, "user", "lies die Datei"),
               H.msg(2, "tool", "[read_file] read D:/x.py from line 1 (4,286 chars)",
                     tool_name="read_file")]
        H.write(self.baseline, H.export(old))
        new_path = self.write_new(new)
        result = apply(analyze(self.baseline, new_path, Options()))

        doc = self.delta()
        self.assertEqual(doc["tool_summary"]["replaced"], 1)
        self.assertEqual(doc["changed_messages"][0]["reason"], "tool_output_replaced_by_marker")
        warnings = " ".join(doc["delta"]["warnings"]).lower()
        self.assertIn("nicht rekonstruier", warnings)
        self.assertEqual(result.counts["changed"], 1)

    def test_ten_reductions_are_counted(self):
        old = [H.msg(100 + i, "tool", "y" * 4000, tool_name="read_file") for i in range(10)]
        new = [H.msg(100 + i, "tool", f"[read_file] read D:/f{i}.py from line 1 (4,000 chars)",
                     tool_name="read_file") for i in range(10)]
        H.write(self.baseline, H.export(old))
        new_path = self.write_new(new)
        plan = analyze(self.baseline, new_path, Options())
        apply(plan)
        doc = self.delta()
        self.assertEqual(doc["tool_summary"]["replaced"], 10)
        self.assertEqual(plan.counts["changed"], 10)


class TestIdentity(Case):
    """Punkt 2: gleiche ID mit anderer UID, Recycling mit geaendertem Inhalt/ID."""

    def test_same_id_with_different_uid_blocks(self):
        old = H.convo(5)
        new = [dict(m) for m in old]
        new[2]["message_uid"] = "f" * 32
        H.write(self.baseline, H.export(old))
        new_path = self.write_new(new)
        plan = analyze(self.baseline, new_path, Options())
        result = apply(plan)

        self.assertTrue(plan.comparison.identity_conflict)
        self.assertIsNotNone(result.blocked_reason)
        self.assertFalse(result.baseline_updated)
        self.assertEqual(json.loads(self.baseline.read_text(encoding="utf-8"))["message_count"], 5)

    def test_recycled_uid_with_changed_id_and_content_blocks(self):
        old = [H.msg(1, "user", "frage eins", uid_seed="recycled"),
               H.msg(2, "assistant", "antwort eins", uid_seed="b"),
               H.msg(3, "user", "frage zwei", uid_seed="c")]
        new = [H.msg(900, "user", "voellig anderer inhalt", uid_seed="recycled"),
               H.msg(901, "assistant", "zweite fassung", uid_seed="recycled"),
               H.msg(2, "assistant", "antwort eins", uid_seed="b"),
               H.msg(3, "user", "frage zwei", uid_seed="c")]
        H.write(self.baseline, H.export(old))
        new_path = self.write_new(new)
        plan = analyze(self.baseline, new_path, Options())
        result = apply(plan)

        self.assertTrue(plan.comparison.identity_conflict)
        self.assertFalse(result.baseline_updated)
        self.assertEqual(json.loads(self.baseline.read_text(encoding="utf-8"))["message_count"], 3)


class TestMetadata(Case):
    """Punkt 3: display_metadata und weitere Audit-Metadaten im Vergleich."""

    def test_display_metadata_change_is_transferred(self):
        old = [H.msg(1, "assistant", "antwort")]
        old[0]["display_metadata"] = {"reasoning_tokens": 100, "display_text": "alt"}
        new = [H.msg(1, "assistant", "antwort")]
        new[0]["display_metadata"] = {"reasoning_tokens": 140, "display_text": "alt"}
        H.write(self.baseline, H.export(old))
        new_path = self.write_new(new)
        result = apply(analyze(self.baseline, new_path, Options()))

        doc = self.delta()
        entry = doc["metadata_changed_messages"][0]
        self.assertEqual(entry["fields"]["display_metadata"]["old"]["reasoning_tokens"], 100)
        self.assertEqual(entry["fields"]["display_metadata"]["new"]["reasoning_tokens"], 140)
        self.assertTrue(result.baseline_updated)

    def test_platform_message_id_change_is_transferred(self):
        old = [H.msg(1, "user", "hallo")]
        old[0]["platform_message_id"] = "telegram-1"
        new = [H.msg(1, "user", "hallo")]
        new[0]["platform_message_id"] = "telegram-2"
        H.write(self.baseline, H.export(old))
        new_path = self.write_new(new)
        apply(analyze(self.baseline, new_path, Options()))
        entry = self.delta()["metadata_changed_messages"][0]
        self.assertEqual(entry["fields"]["platform_message_id"],
                         {"old": "telegram-1", "new": "telegram-2"})


class TestRedundancy(Case):
    """Punkt 4: reasoning_details und codex_reasoning_items nur bei Beleg."""

    def test_reasoning_details_with_extra_keys_is_kept(self):
        message = H.msg(1, "assistant", "x", reasoning="Denktext")
        message["reasoning_details"] = json.dumps([
            {"type": "reasoning.text", "format": "text", "index": 0, "text": "Denktext",
             "data": "verschluesselt"}])
        self.assertIn("reasoning_details", project_message(message, "audit", frozenset()))

    def test_reasoning_details_with_structural_keys_only_is_dropped(self):
        message = H.msg(1, "assistant", "x", reasoning="Denktext")
        message["reasoning_details"] = json.dumps([
            {"type": "reasoning.text", "format": "text", "index": 0, "text": "Denktext"}])
        self.assertNotIn("reasoning_details", project_message(message, "audit", frozenset()))

    def test_codex_items_only_dropped_when_purely_encrypted(self):
        pure = json.dumps([{"type": "reasoning", "encrypted_content": "gAAAA"}])
        mixed = json.dumps([{"type": "reasoning", "encrypted_content": "gAAAA",
                             "summary": "sichtbare Zusammenfassung"}])
        self.assertTrue(codex_items_are_encrypted(pure))
        self.assertFalse(codex_items_are_encrypted(mixed))

        message = H.msg(1, "assistant", "x")
        message["codex_reasoning_items"] = pure
        self.assertNotIn("codex_reasoning_items", project_message(message, "audit", frozenset()))
        message["codex_reasoning_items"] = mixed
        self.assertIn("codex_reasoning_items", project_message(message, "audit", frozenset()))


class TestVersion(Case):
    def test_uniform_version(self):
        self.assertEqual(pipeline.VERSION, "2.0.2")
        H.write(self.baseline, H.export(H.convo(3)))
        new_path = self.write_new(H.convo(5))
        apply(analyze(self.baseline, new_path, Options()))
        doc = self.delta()
        self.assertIn("2.0.2", doc["delta"]["tool"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
