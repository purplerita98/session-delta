"""GUI-Tests ohne Maus: Fenster real aufbauen, Vorschau und Ausfuehrung
programmatisch ausloesen, Bestaetigungsdialog ersetzen."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

import helpers as H

try:
    import tkinter as tk
    TK_OK = True
except Exception:  # noqa: BLE001
    TK_OK = False

if TK_OK:
    from sessiondelta import gui


@unittest.skipUnless(TK_OK, "tkinter nicht verfuegbar")
class TestGui(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sd-gui-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.baseline = H.write(self.tmp / "session.json", H.export(H.convo(6)))
        self.new = H.write(self.tmp / "neu.json", H.export(H.convo(9)))
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"kein Display: {exc}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.app = gui.SessionDeltaApp(self.root)
        self.app.baseline_var.set(str(self.baseline))
        self.app.new_var.set(str(self.new))

    # ------------------------------------------------------------------ #
    def test_preview_fills_stats_without_writing(self):
        before = H.snapshot(self.tmp)
        plan = self.app.preview()
        self.assertIsNotNone(plan)
        self.assertEqual(self.app.stat_vars["added"].get(), "3")
        self.assertEqual(self.app.stat_vars["changed"].get(), "0")
        self.assertEqual(self.app.stat_vars["removed"].get(), "0")
        self.assertEqual(self.app.stat_vars["total"].get(), "9")
        self.assertEqual(self.app.status_var.get(), "Vorschau berechnet.")
        self.assertIn("Delta", self.app.last_render)
        self.assertEqual(H.snapshot(self.tmp), before)

    def test_confirm_declined_writes_nothing(self):
        before = H.snapshot(self.tmp)
        asked = []
        self.app._confirm_baseline = lambda plan: (asked.append(plan), False)[1]
        result = self.app.execute(confirm=True)
        self.assertTrue(asked)
        self.assertIsNone(result)
        self.assertEqual(H.snapshot(self.tmp), before)
        self.assertIn("Abgebrochen", self.app.status_var.get())
        self.assertIn("nichts geschrieben", self.app.last_render)

    def test_confirm_accepted_writes_delta(self):
        self.app._confirm_baseline = lambda plan: True
        result = self.app.execute(confirm=True)
        self.assertIsNotNone(result)
        self.assertTrue(result.delta_path.exists())
        self.assertTrue(result.baseline_updated)
        self.assertEqual(result.counts["added"], 3)
        self.assertIn("aktualisiert", self.app.status_var.get())
        self.assertEqual(str(self.app.open_button["state"]), "normal")

    def test_blocked_case_skips_confirmation_and_keeps_baseline(self):
        bad = H.write(self.tmp / "fremd.json", H.export(H.convo(8), session_id="andere"))
        self.app.new_var.set(str(bad))
        self.app.preview()
        self.assertIn("BASIS BLEIBT UNVERÄNDERT", self.app.last_render)
        asked = []
        self.app._confirm_baseline = lambda plan: (asked.append(plan), True)[1]
        result = self.app.execute(confirm=True)
        self.assertFalse(asked, "ohne Basisupdate darf nicht bestaetigt werden")
        self.assertIsNotNone(result)
        self.assertFalse(result.baseline_updated)
        self.assertIn("Basis NICHT ersetzt", self.app.last_render)
        self.assertEqual(json.loads(self.baseline.read_text(encoding="utf-8"))["message_count"], 6)

    def test_nothing_to_do(self):
        self.app.new_var.set(str(self.baseline))
        asked = []
        self.app._confirm_baseline = lambda plan: (asked.append(plan), True)[1]
        result = self.app.execute(confirm=True)
        self.assertIsNone(result)
        self.assertFalse(asked)
        self.assertIn("Keine Änderung", self.app.last_render)

    # ------------------------------------------------------------------ #
    def test_profile_cards_switch_profile(self):
        self.assertEqual(self.app.profile_var.get(), "audit")
        self.app.select_profile("compact")
        self.assertEqual(self.app.profile_var.get(), "compact")
        self.app.preview()
        self.assertEqual(self.app.plan.profile, "compact")
        self.assertIn("Profil compact", self.app.info_var.get())

    def test_primary_button_label_follows_checkbox(self):
        self.assertIn("Basis aktualisieren", self.app.run_button.cget("text"))
        self.app.update_var.set(False)
        self.assertIn("Basis unverändert", self.app.run_button.cget("text"))
        self.app.update_var.set(True)
        self.assertIn("Basis aktualisieren", self.app.run_button.cget("text"))

    def test_dark_palette_is_applied(self):
        self.assertEqual(self.root.cget("bg"), gui.BG)
        self.assertEqual(self.app.preview_text.cget("bg"), gui.SURFACE)
        self.assertEqual(self.app.preview_text.cget("fg"), gui.TEXT)
        self.assertNotEqual(gui.TEXT.lower(), "#ffffff", "kein reines Weiss")


@unittest.skipUnless(TK_OK, "tkinter nicht verfuegbar")
class TestGuiShrink(unittest.TestCase):
    """Einzel-Export im GUI: zweites Feld leer -> nur kuerzen, mit Warnung."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sd-gui-shrink-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        messages = H.convo(4) + [H.msg(104, "system", "Systemvorgabe"),
                                 H.msg(105, "assistant", "Antwort")] 
        self.source = H.write(self.tmp / "session.json", H.export(messages))
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"kein Display: {exc}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.app = gui.SessionDeltaApp(self.root)
        self.app.baseline_var.set(str(self.source))

    def test_preview_shrink_shows_warning_and_writes_nothing(self):
        before = H.snapshot(self.tmp)
        self.app.select_profile("compact")
        plan = self.app.preview()
        self.assertIsNotNone(plan)
        self.assertIn("kein Delta", self.app.last_render)
        self.assertIn("Einzel-Export", self.app.last_render)
        self.assertEqual(H.snapshot(self.tmp), before)
        self.assertIn("Export kürzen", self.app.run_button.cget("text"))

    def test_preview_shrink_rejects_full_profile(self):
        self.app.select_profile("full")
        self.assertIsNone(self.app.preview())
        self.assertIn("kürzt nichts", self.app.last_render)

    def test_execute_shrink_asks_with_warning_and_writes_compact_export(self):
        self.app.select_profile("compact")
        before = H.snapshot(self.tmp)
        asked = []
        self.app._confirm_shrink = lambda plan: (asked.append(plan), True)[1]
        result = self.app.execute(confirm=True)
        self.assertTrue(asked)
        self.assertIsNotNone(result)
        self.assertEqual(result.out_path.name, "session.compact-v001.json")
        self.assertEqual(H.snapshot(self.tmp)[self.source.name], before[self.source.name])
        doc = json.loads(result.out_path.read_text(encoding="utf-8"))
        self.assertEqual(doc["profile"], "compact")
        self.assertEqual(doc["message_count"], len(doc["messages"]))
        self.assertIn("Einzel-Export", self.app.last_render)
        self.assertIn("kein Delta", self.app.last_render)
        self.assertEqual(str(self.app.open_button["state"]), "normal")

    def test_execute_shrink_declined_writes_nothing(self):
        self.app.select_profile("compact")
        before = H.snapshot(self.tmp)
        self.app._confirm_shrink = lambda plan: False
        self.assertIsNone(self.app.execute(confirm=True))
        self.assertEqual(H.snapshot(self.tmp), before)
        self.assertIn("nichts geschrieben", self.app.last_render)


if __name__ == "__main__":
    unittest.main(verbosity=2)
