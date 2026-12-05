"""Tests gegen echte, unabhaengig erzeugte Hermes-Exporte derselben Sitzung.

Die Paare sind zeitlich aufeinanderfolgende Exporte (verschiedene exported_at,
wachsende message_count), nicht kuenstlich zerschnittene Dateien.
"""

from __future__ import annotations

import glob
import json
import shutil
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path

import helpers as H
from sessiondelta import fsio
from sessiondelta.pipeline import Options, analyze, apply


def discover_pairs(limit: int = 20):
    """Alle Paare (aelterer Export, spaeterer Export) je Sitzung."""
    by_session = defaultdict(list)
    artifacts = (".delta-v", ".baseline-v", ".delta-journal", ".delta-lock")
    for file_name in sorted(glob.glob(str(H.REAL_DIR / "*.json"))):
        if any(marker in Path(file_name).name for marker in artifacts):
            continue
        doc = json.loads(Path(file_name).read_text(encoding="utf-8"))
        by_session[doc.get("session_id")].append((doc.get("exported_at") or "", Path(file_name)))
    pairs = []
    chains = []
    for session_id, items in by_session.items():
        items.sort()
        chains.append(items)
        for first, second in zip(items, items[1:]):
            pairs.append((session_id, first, second))
    pairs.sort(key=lambda item: (item[1][0], item[2][0]))
    return pairs[:limit], chains


@unittest.skipUnless(H.REAL_DIR.is_dir(), "keine echten Exporte vorhanden")
class TestRealPairs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pairs, cls.chains = discover_pairs()
        if not cls.pairs:
            raise unittest.SkipTest("keine Paare gefunden")

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sd-real-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def _run_pair(self, index, session_id, first, second, profile="audit"):
        workdir = self.tmp / f"pair{index}"
        workdir.mkdir()
        baseline = workdir / "session.json"
        shutil.copy2(first[1], baseline)
        before = json.loads(baseline.read_text(encoding="utf-8"))
        before_sha = fsio.sha256_file(baseline)
        after = json.loads(second[1].read_text(encoding="utf-8"))

        plan = analyze(baseline, second[1], Options(profile=profile))
        result = apply(plan)
        if plan.nothing_to_do:
            self.assertFalse(result.baseline_updated)
            self.assertEqual(fsio.sha256_file(baseline), before_sha)
            return plan, result, None, baseline, after, before_sha

        delta_file = workdir / "session.delta-v001.json"
        self.assertTrue(delta_file.is_file())
        delta = json.loads(delta_file.read_text(encoding="utf-8"))

        # Nur Neues im Delta: keine Nachricht, die es in der Basis schon gab.
        old_ids = {m["id"] for m in before["messages"]}
        new_ids = [m["id"] for m in delta["messages"]]
        self.assertFalse(old_ids.intersection(new_ids),
                         "Delta enthaelt Nachrichten, die schon in der Basis waren")
        self.assertEqual(len(new_ids), len(set(new_ids)))

        expected_new = {m["id"] for m in after["messages"]} - old_ids
        if profile == "audit":
            self.assertEqual(set(new_ids), expected_new)
        self.assertEqual(result.counts["added"], len(expected_new))

        self.assertEqual(delta["delta"]["baseline"]["messages"], len(before["messages"]))
        self.assertEqual(delta["delta"]["new_export"]["messages"], len(after["messages"]))
        self.assertEqual(delta["delta"]["key_mode"], "id")
        self.assertTrue(result.verified)
        return plan, result, delta, baseline, after, before_sha

    def test_all_pairs(self):
        self.assertGreaterEqual(len(self.pairs), 2, "mindestens zwei echte Paare erwartet")
        for index, (session_id, first, second) in enumerate(self.pairs):
            with self.subTest(pair=f"{first[1].name} -> {second[1].name}"):
                plan, result, delta, baseline, after, before_sha = self._run_pair(
                    index, session_id, first, second)
                if plan.nothing_to_do:
                    # gleicher Inhalt, nur exported_at verschieden: kein Schreibvorgang
                    self.assertEqual(fsio.sha256_file(baseline), before_sha)
                    continue
                if plan.comparison.identity_conflict:
                    # Erwartetes Verhalten: Delta ja, Basis nein.
                    self.assertIsNotNone(result.blocked_reason)
                    self.assertFalse(result.baseline_updated)
                    self.assertEqual(fsio.sha256_file(baseline), before_sha)
                else:
                    self.assertTrue(result.baseline_updated,
                                    f"Basis nicht aktualisiert: {result.blocked_reason}")
                    self.assertEqual(fsio.sha256_file(baseline), fsio.sha256_file(second[1]))
                    self.assertEqual(json.loads(baseline.read_text(encoding="utf-8"))["message_count"],
                                     len(after["messages"]))
                self.assertEqual(delta["delta"]["counts"]["added"], result.counts["added"])

    def test_pair_metadata_is_from_two_distinct_runs(self):
        for session_id, first, second in self.pairs[:3]:
            before = json.loads(first[1].read_text(encoding="utf-8"))
            after = json.loads(second[1].read_text(encoding="utf-8"))
            self.assertNotEqual(before["exported_at"], after["exported_at"])
            self.assertLess(len(before["messages"]), len(after["messages"]))
            self.assertNotEqual(fsio.sha256_file(first[1]), fsio.sha256_file(second[1]))

    def test_profiles_on_real_delta(self):
        plan = None
        for _session_id, first, second in self.pairs:
            candidate = analyze(Path(first[1]), second[1], Options(profile="audit"))
            if candidate.counts["added"] > 0:
                plan = candidate
                break
        self.assertIsNotNone(plan, "kein Paar mit Zuwachs gefunden")
        sizes = plan.sizes
        self.assertLess(sizes["compact"], sizes["audit"])
        self.assertLess(sizes["audit"], sizes["full"])
        full_doc = plan  # nur Metadaten
        self.assertGreater(sizes["full"], 0)

    def test_sequential_chain_versions(self):
        """Mehrere aufeinanderfolgende Exporte derselben Sitzung."""
        chain = max((c for c in self.chains if len(c) >= 3), key=len, default=None)
        if chain is None:
            self.skipTest("keine Sitzung mit drei Exporten")
        workdir = self.tmp / "chain"
        workdir.mkdir()
        baseline = workdir / "session.json"
        shutil.copy2(chain[0][1], baseline)
        counts = []
        for step, (_, path) in enumerate(chain[1:], start=1):
            plan = analyze(baseline, path, Options())
            result = apply(plan)
            if result.nothing_to_do:
                break
            counts.append(result.counts["added"])
            delta = json.loads((workdir / f"session.delta-v{step:03d}.json").read_text(encoding="utf-8"))
            self.assertEqual(delta["message_count"], result.counts["included"])
            if result.blocked_reason:
                # Identitaetskonflikt: Basis bleibt stehen, Kette endet hier.
                self.assertFalse(result.baseline_updated)
                break
            self.assertEqual(fsio.sha256_file(baseline), fsio.sha256_file(path))
        self.assertTrue(counts)
        self.assertGreaterEqual(len(counts), 1)

    def test_compaction_pair_is_reported(self):
        """Das Paar mit 89 verdichteten Nachrichten muss Verdichtung melden."""
        session_id, first, second = next(
            ((s, a, b) for s, a, b in self.pairs
             if "aufbau" in a[1].name and "aufbau" in b[1].name), (None, None, None))
        if session_id is None:
            self.skipTest("Verdichtungs-Paar nicht vorhanden")
        plan = analyze(Path(first[1]), second[1], Options())
        self.assertTrue(plan.comparison.compaction_detected)
        self.assertGreater(plan.counts["removed"] + plan.counts["changed"], 0)
        self.assertGreater(plan.counts["metadata_changed"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
