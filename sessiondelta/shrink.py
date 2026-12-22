"""Einzelnen Export kuerzen - ohne Vergleich und ohne Delta.

full > audit > compact mit nur einer Datei: die vorliegende Datei wird nach
denselben Profilregeln wie im Delta gekuerzt (SPEC §6); die Originaldatei
bleibt unangetastet. Das Ergebnis ist ein gueltiger Export und heisst
<stem>.<profil>-vNNN.json (audit oder compact, kein "delta").
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import fsio
from .errors import InputError, VerificationError
from .pipeline import DELTA_SCHEMA
from .schema import compact_filter, empty_field_names, project_message, validate_export

SHRINK_PROFILES = ("audit", "compact")

SHRINK_WARNING = (
    "Einzel-Export ohne zweiten Export: es wird nur die vorliegende Datei gekuerzt "
    "(kein Vergleich, kein Delta). Die Originaldatei bleibt unveraendert."
)


@dataclass
class ShrinkPlan:
    source_path: Path
    profile: str
    source_sha: str
    source_size: int
    messages_before: int
    out_doc: dict
    out_bytes: bytes
    sizes: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    @property
    def messages_after(self) -> int:
        return len(self.out_doc["messages"])

    @property
    def dropped_messages(self) -> int:
        return self.messages_before - self.messages_after


@dataclass
class ShrinkResult:
    plan: ShrinkPlan
    out_path: Path
    reused: bool = False
    verified: list[str] = field(default_factory=list)

    @property
    def warnings(self) -> list[str]:
        return self.plan.warnings


def _check_profile(profile: str) -> None:
    if profile not in SHRINK_PROFILES:
        raise InputError(
            f"Zum Kuerzen erlaubte Profile: {', '.join(SHRINK_PROFILES)} (nicht '{profile}')."
        )


def build_shrunk_export(doc: dict, profile: str, source_sha: str) -> dict:
    """Export nach den Profilregeln der SPEC verkleinern (full > audit > compact)."""
    _check_profile(profile)
    messages = doc["messages"]
    empty = empty_field_names(messages)
    header_sid = doc.get("session_id") if isinstance(doc.get("session_id"), str) else None
    only_visible = profile == "compact"
    kept = []
    for message in messages:
        if only_visible and not compact_filter(message):
            continue
        kept.append(project_message(message, profile, empty, header_sid))

    out: dict = {}
    for key, value in doc.items():
        if key == "messages":
            out["messages"] = kept
        elif key == "message_count":
            out["message_count"] = len(kept)
        elif key in ("profile", "derived_from"):
            continue
        else:
            out[key] = value
    if "messages" not in out:
        out["messages"] = kept
    if "message_count" not in doc:
        out["message_count"] = len(kept)
    out["profile"] = profile
    out["derived_from"] = {
        "kind": "shrunk-export",
        "source_sha256": source_sha,
        "note": "Gekuerzter Einzel-Export, kein Delta; die Quelle bleibt unveraendert.",
    }
    return out


def shrink_plan(path: Path, profile: str) -> ShrinkPlan:
    """Quelle lesen, pruefen und den gekuerzten Export berechnen - ohne zu schreiben."""
    _check_profile(profile)
    raw = fsio.read_bytes(path)
    source_sha = fsio.sha256_bytes(raw)
    doc = fsio.parse_json_bytes(raw, path)
    if isinstance(doc, dict) and doc.get("schema") == DELTA_SCHEMA:
        raise InputError(
            f"{path.name}: Das ist ein Delta-Dokument, kein Export. Kuerzen braucht einen Export."
        )
    validation = validate_export(doc, f"Export ({path.name})")
    validation.require("Export")
    messages = doc["messages"]
    out_doc = build_shrunk_export(doc, profile, source_sha)
    out_bytes = fsio.encode_json(out_doc)
    sizes = {"full": len(raw)}
    for name in SHRINK_PROFILES:
        if name == profile:
            sizes[name] = len(out_bytes)
        else:
            sizes[name] = len(fsio.encode_json(build_shrunk_export(doc, name, source_sha)))
    return ShrinkPlan(
        source_path=path,
        profile=profile,
        source_sha=source_sha,
        source_size=len(raw),
        messages_before=len(messages),
        out_doc=out_doc,
        out_bytes=out_bytes,
        sizes=sizes,
        warnings=[SHRINK_WARNING],
    )


def _verify_written(path: Path, plan: ShrinkPlan) -> list[str]:
    checks: list[str] = []
    if not path.is_file():
        raise VerificationError(f"Gekuerzter Export wurde nicht geschrieben: {path}")
    actual = path.read_bytes()
    if actual != plan.out_bytes:
        raise VerificationError(
            f"Gekuerzter Export weicht von den erzeugten Daten ab "
            f"({len(actual)} vs. {len(plan.out_bytes)} Bytes)."
        )
    checks.append("bytes")
    doc = fsio.load_json(path)
    checks.append("parse")
    validation = validate_export(doc, f"Gekuerzter Export ({path.name})")
    if validation.errors:
        raise VerificationError(
            "Inhalt des gekuerzten Exports ist ungueltig: " + "; ".join(validation.errors)
        )
    checks.append("schema")
    if (doc.get("profile") != plan.profile
            or doc.get("message_count") != plan.messages_after
            or len(doc.get("messages", [])) != plan.messages_after):
        raise VerificationError(
            f"Nachrichtenzahlen des gekuerzten Exports stimmen nicht "
            f"({doc.get('message_count')} vs. {plan.messages_after})."
        )
    checks.append("counts")
    if fsio.sha256_file(plan.source_path) != plan.source_sha:
        raise VerificationError(
            "Die Quelldatei wurde waehrend des Laufs geaendert - der gekuerzte Export "
            "wird nicht als gueltig gemeldet. Bitte erneut starten."
        )
    checks.append("source")
    return checks


def shrink_apply(plan: ShrinkPlan, out: Path | None = None) -> ShrinkResult:
    """Gekuerzten Export exklusiv schreiben (nie ueberschreiben) und verifizieren."""
    reused = False
    if out is not None:
        fsio.assert_no_collision({"Quelle": plan.source_path, "Ziel": out})
        if out.exists():
            raise InputError(f"Zieldatei existiert bereits und wird nicht ueberschrieben: {out}")
        out_path = out
        try:
            fsio.write_new_exclusive(out_path, plan.out_bytes)
        except FileExistsError:
            raise InputError(
                f"Zieldatei existiert bereits und wird nicht ueberschrieben: {out}"
            ) from None
    else:
        directory = plan.source_path.parent
        stem = fsio.base_stem(plan.source_path, SHRINK_PROFILES)
        out_path = None
        for _num, candidate in fsio.existing_versions(directory, stem, plan.profile, "json"):
            try:
                if candidate.read_bytes() == plan.out_bytes:
                    out_path = candidate
                    reused = True
                    break
            except OSError:
                continue
        if out_path is None:
            for _ in range(64):
                out_path = fsio.next_versioned_path(directory, stem, plan.profile)[0]
                try:
                    fsio.write_new_exclusive(out_path, plan.out_bytes)
                    break
                except FileExistsError:
                    continue
            else:
                raise InputError("Kein freier Versionsname fuer den gekuerzten Export gefunden.")
    verified = _verify_written(out_path, plan)
    if reused:
        verified.insert(0, "payload")
    return ShrinkResult(plan=plan, out_path=out_path, reused=reused, verified=verified)


def shrink_export(path: Path, profile: str, out: Path | None = None) -> ShrinkResult:
    """Einzelnen Export kuerzen und als neuen Export ablegen (Quelle bleibt unangetastet)."""
    return shrink_apply(shrink_plan(path, profile), out=out)
