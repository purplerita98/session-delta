"""Transaktionsjournal und Wiederherstellung.

Jede Basisaktualisierung ist eine Transaktion mit festen Zustaenden. Das
Journal liegt neben der Basisdatei und wird nur bei Erfolg entfernt. Bricht
ein Lauf ab, bleibt es stehen und dokumentiert, wie weit er kam.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from . import fsio
from .errors import InputError

STATES = ("prepared", "delta_written", "delta_verified", "backup_written", "baseline_replaced")


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


@dataclass
class Journal:
    path: Path
    data: dict

    @classmethod
    def create(cls, path: Path, baseline: Path, baseline_sha: str, baseline_exists: bool,
               new_export: Path, new_sha: str, delta: Path | None) -> "Journal":
        data = {
            "journal": "sessiondelta/v1",
            "transaction": f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}-{os.getpid()}",
            "created_at": _now(),
            "status": "prepared",
            "history": [{"status": "prepared", "at": _now()}],
            "baseline": {
                "path": str(baseline.resolve()),
                "sha256_before": baseline_sha,
                "existed": baseline_exists,
                "backup": None,
            },
            "new_export": {"path": str(new_export.resolve()), "sha256": new_sha},
            "delta": {"path": str(delta.resolve()) if delta else None, "sha256": None},
        }
        journal = cls(path=path, data=data)
        journal.save()
        return journal

    def save(self) -> None:
        fsio.write_atomic(self.path, fsio.encode_json(self.data))

    def set(self, status: str, **extra) -> None:
        self.data["status"] = status
        self.data["history"].append({"status": status, "at": _now()})
        self.data.update(extra)
        self.save()

    def finish(self) -> None:
        self.data["status"] = "done"
        self.path.unlink(missing_ok=True)

    # ------------------------------------------------------------------ #
    @classmethod
    def load(cls, path: Path) -> "Journal":
        if not path.is_file():
            raise InputError(f"Kein Journal gefunden: {path}")
        doc = fsio.load_json(path)
        if not isinstance(doc, dict) or "baseline" not in doc:
            raise InputError(f"{path.name} ist kein SessionDelta-Journal.")
        return cls(path=path, data=doc)


def journal_path_for(baseline: Path) -> Path:
    return baseline.with_name(baseline.stem + ".delta-journal.json")


def orphaned_journal(baseline: Path) -> Path | None:
    path = journal_path_for(baseline)
    return path if path.is_file() else None


@dataclass
class RecoveryReport:
    journal: Path
    status: str
    baseline: Path
    current_sha: str | None
    expected_before: str | None
    restored: bool
    message: str


def recover(journal_path: Path) -> RecoveryReport:
    """Stellt den Zustand vor der Transaktion wieder her, falls die Basis
    bereits ersetzt wurde und das Journal den Abschluss nicht bestaetigt."""
    journal = Journal.load(journal_path)
    baseline = Path(journal.data["baseline"]["path"])
    before = journal.data["baseline"].get("sha256_before")
    backup = journal.data["baseline"].get("backup")
    status = journal.data.get("status", "?")

    current = fsio.sha256_file(baseline) if baseline.is_file() else None

    if status == "done":
        report = RecoveryReport(journal_path, status, baseline, current, before, False,
                                "Transaktion war abgeschlossen - nichts zu tun.")
    elif current is not None and before is not None and current == before:
        journal.finish()
        report = RecoveryReport(journal_path, status, baseline, current, before, False,
                                "Basis ist unveraendert (Stand vor der Transaktion) - "
                                "Journal entfernt, nichts wiederherzustellen.")
    elif current is None and not before:
        journal.finish()
        report = RecoveryReport(journal_path, status, baseline, current, before, False,
                                "Es gab und gibt keine Basisdatei - Journal entfernt.")
    elif backup and Path(backup).is_file():
        backup_sha = fsio.sha256_file(Path(backup))
        if before and backup_sha != before:
            report = RecoveryReport(journal_path, status, baseline, current, before, False,
                                    f"Sicherung {backup} passt nicht zum erwarteten Stand "
                                    f"({backup_sha[:12]} != {before[:12]}) - nicht zurueckgespielt.")
        else:
            fsio.copy_atomic(Path(backup), baseline)
            restored_sha = fsio.sha256_file(baseline)
            ok = restored_sha == before
            report = RecoveryReport(journal_path, status, baseline, restored_sha, before, ok,
                                    f"Basis aus Sicherung wiederhergestellt ({restored_sha[:12]})."
                                    if ok else "Wiederherstellung ergab abweichenden Hash.")
    else:
        report = RecoveryReport(journal_path, status, baseline, current, before, False,
                                "Keine passende Sicherung vorhanden - Basis bleibt unveraendert.")

    if report.restored:
        journal.set("recovered", recovered_at=_now())
        target, _ = fsio.next_versioned_path(
            journal.path.parent,
            journal.path.stem,
            "recovered",
            journal.path.suffix or ".json",
        )
        journal.path.rename(target)
    return report
