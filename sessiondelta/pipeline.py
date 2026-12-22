"""Ablauf: analysieren (nur lesen) -> sperren -> schreiben -> verifizieren -> Basis ersetzen.

Feste Regeln:

1. Sperre auf der Basisdatei (Betriebssystem-Sperre, faellt bei Absturz weg)
2. Eingaben erneut pruefen (Hash, Existenz)
3. Journal anlegen
4. Delta unter neuem Namen exklusiv anlegen (nie ueberschreiben)
5. Vorhandenes Delta mit gleichem Fingerprint gegen den neu berechneten
   Payload vergleichen - Fingerprint allein genuegt nicht
6. Delta von Platte zuruecklesen und Byte fuer Byte verifizieren
7. Eingaben unmittelbar vor der Uebernahme erneut pruefen
8. Sicherung anlegen, Basis atomar ersetzen, Hash pruefen
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import compare as cmp_mod
from . import fsio
from . import journal as journal_mod
from .errors import InputError, SessionDeltaError, VerificationError
from .schema import (DEFAULT_PROFILE, PROFILE_DOC, PROFILES, compact_filter,
                     empty_field_names, project_message, validate_export)

TOOL = "SessionDelta"
VERSION = "2.1.0"
DELTA_SCHEMA = "sessiondelta/delta-v2"
VOLATILE_META = ("generated_at", "baseline_update")


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


@dataclass
class Options:
    profile: str = DEFAULT_PROFILE
    out: Path | None = None
    text: bool = False
    text_path: Path | None = None
    update_baseline: bool = True
    force_session: bool = False
    force_baseline: bool = False
    allow_shrink: bool = False
    first_run: bool = False


@dataclass
class Plan:
    baseline_path: Path
    new_path: Path
    profile: str
    old_doc: dict
    new_doc: dict
    old_msgs: list[dict]
    new_msgs: list[dict]
    comparison: cmp_mod.Comparison
    baseline_sha: str | None
    new_sha: str
    baseline_exists: bool
    warnings: list[str] = field(default_factory=list)
    blocked_reason: str | None = None
    delta_doc: dict | None = None
    delta_bytes: bytes | None = None
    delta_path: Path | None = None
    text_path: Path | None = None
    backup_path: Path | None = None
    journal_path: Path | None = None
    lock_path: Path | None = None
    fingerprint: str | None = None
    nothing_to_do: bool = False
    update_baseline: bool = True
    sizes: dict[str, int] = field(default_factory=dict)
    tool_summary: dict = field(default_factory=dict)

    @property
    def counts(self) -> dict[str, int]:
        counts = self.comparison.counts
        counts["included"] = len(self.delta_doc["messages"]) if self.delta_doc else 0
        return counts

    @property
    def can_update_baseline(self) -> bool:
        return self.blocked_reason is None


# --------------------------------------------------------------------------- #
# Analyse (ohne Schreiben)
# --------------------------------------------------------------------------- #
def _load_export(path: Path, role: str):
    doc = fsio.load_json(path)
    validation = validate_export(doc, f"{role} ({path.name})")
    validation.require(role)
    return doc, doc["messages"], validation


def tool_summary_stats(comparison: cmp_mod.Comparison) -> dict:
    replaced = sum(
        1 for old_msg, new_msg, _fields in comparison.changed
        if cmp_mod.is_tool_summary_marker(new_msg.get("content"), new_msg.get("tool_name"))
        and not cmp_mod.is_tool_summary_marker(old_msg.get("content"), old_msg.get("tool_name"))
    )
    in_added = sum(1 for message in comparison.added
                   if cmp_mod.is_tool_summary_marker(message.get("content"), message.get("tool_name")))
    return {
        "replaced": replaced,
        "in_added": in_added,
        "note": ("Bereits im Export durch einen Zusammenfassungsmarker ersetzte Tool-Ergebnisse "
                 "sind nicht rekonstruierbar. SessionDelta kann den urspruenglichen Inhalt "
                 "nicht wiederherstellen."),
    }


def analyze(baseline_path: Path, new_path: Path, options: Options) -> Plan:
    if options.profile not in PROFILES:
        raise InputError(f"Unbekanntes Profil '{options.profile}'. Erlaubt: {', '.join(PROFILES)}")
    if not new_path.is_file():
        raise InputError(f"Neuer Export nicht gefunden: {new_path}")

    baseline_exists = baseline_path.is_file()
    if not baseline_exists and not options.first_run:
        raise InputError(
            f"Basisdatei nicht gefunden: {baseline_path}\n"
            "Fuer den ersten Lauf: --first-run verwenden (dann gilt alles als neu)."
        )
    if baseline_exists and not options.first_run:
        orphan = journal_mod.orphaned_journal(baseline_path)
        if orphan is not None:
            raise InputError(
                f"Verwaistes Journal gefunden: {orphan}\n"
                "Ein frueherer Lauf wurde nicht abgeschlossen. Mit --recover pruefen "
                "(stellt bei Bedarf die Basis aus der Sicherung wieder her)."
            )

    new_sha = fsio.sha256_file(new_path)
    new_doc, new_msgs, new_validation = _load_export(new_path, "Neuer Export")

    if baseline_exists:
        baseline_sha = fsio.sha256_file(baseline_path)
        old_doc, old_msgs, old_validation = _load_export(baseline_path, "Basis")
    else:
        baseline_sha = None
        old_msgs = []
        old_doc = {"messages": [], "session_id": new_doc.get("session_id")}
        old_validation = None

    warnings: list[str] = list(new_validation.warnings)
    if old_validation is not None:
        warnings += [f"Basis: {w}" for w in old_validation.warnings]

    old_sid = old_doc.get("session_id")
    new_sid = new_doc.get("session_id")
    session_mismatch = bool(old_sid and new_sid and old_sid != new_sid)

    if len(new_msgs) < len(old_msgs) and not options.allow_shrink:
        raise InputError(
            f"Der neue Export hat weniger Nachrichten ({len(new_msgs)}) als die Basis "
            f"({len(old_msgs)}). Moeglicherweise sind die Dateien vertauscht. "
            "Mit --allow-shrink trotzdem vergleichen."
        )

    comparison = cmp_mod.compare(old_msgs, new_msgs)
    warnings += comparison.warnings
    warnings += cmp_mod.order_check(old_msgs, new_msgs)

    summary = tool_summary_stats(comparison)
    if summary["replaced"] or summary["in_added"]:
        warnings.append(
            f"{summary['replaced'] + summary['in_added']} Tool-Ergebnis(se) wurden bereits vor dem "
            "Export durch einen Zusammenfassungsmarker ersetzt; der urspruengliche Inhalt ist "
            "nicht rekonstruierbar."
        )

    plan = Plan(
        baseline_path=baseline_path,
        new_path=new_path,
        profile=options.profile,
        old_doc=old_doc,
        new_doc=new_doc,
        old_msgs=old_msgs,
        new_msgs=new_msgs,
        comparison=comparison,
        baseline_sha=baseline_sha,
        new_sha=new_sha,
        baseline_exists=baseline_exists,
        warnings=warnings,
        update_baseline=options.update_baseline,
        tool_summary=summary,
    )

    blocked = None
    if session_mismatch and not options.force_session:
        blocked = (
            f"Die Exporte gehoeren zu verschiedenen Sitzungen ({old_sid} vs. {new_sid}). "
            "Mit --force-session ueberschreibbar."
        )
    elif comparison.identity_conflict:
        blocked = (
            "Identitaetskonflikt: numerische IDs weichen ab und message_uid ist nicht eindeutig "
            "(Recycling). Die Basis wird nicht automatisch ersetzt."
        )
    elif comparison.duplicate_keys:
        blocked = (
            "Mehrdeutige Nachrichten-IDs (Schluessel kommt mehrfach vor). "
            "Die Basis wird nicht automatisch ersetzt."
        )
    elif comparison.ambiguous:
        blocked = (
            "Kein eindeutiges ID-Feld. Vergleich nur ueber Inhalts-Hash - "
            "die Basis wird nicht automatisch ersetzt."
        )
    elif not comparison.continuity_ok:
        blocked = (
            "Die Reihenfolge gemeinsamer Nachrichten ist nicht erhalten. "
            "Die Basis wird nicht automatisch ersetzt."
        )
    if blocked and options.force_baseline:
        blocked = None
        warnings.append("Sicherheitsregel per --force-baseline ueberstimmt.")

    plan.blocked_reason = blocked

    # Ohne inhaltliche Aenderung wird nichts geschrieben - auch nicht, wenn sich
    # nur exported_at unterscheidet.
    if not comparison.has_delta:
        plan.nothing_to_do = True
        plan.update_baseline = False
        return plan

    plan.delta_doc = build_delta_doc(plan)
    plan.delta_bytes = fsio.encode_json(plan.delta_doc)
    plan.fingerprint = plan.delta_doc["delta"]["fingerprint"]
    plan.sizes = profile_sizes(plan)

    delta_dir = baseline_path.parent
    delta_dir.mkdir(parents=True, exist_ok=True)

    if options.out is not None:
        if options.out.exists():
            raise InputError(f"Zieldatei existiert bereits und wird nicht ueberschrieben: {options.out}")
        delta_path = options.out
    else:
        existing = fsio.find_by_fingerprint(delta_dir, "delta", plan.fingerprint)
        delta_path = existing if existing is not None else fsio.next_versioned_path(
            delta_dir, baseline_path.stem, "delta")[0]

    if options.text_path is not None:
        if options.text_path.exists():
            raise InputError(f"Textdatei existiert bereits und wird nicht ueberschrieben: {options.text_path}")
        text_path = options.text_path
    elif options.text:
        text_path = delta_path.with_suffix(".md")
    else:
        text_path = None

    backup_path = fsio.next_versioned_path(delta_dir, baseline_path.stem, "baseline")[0]
    journal_path = journal_mod.journal_path_for(baseline_path)
    lock_path = baseline_path.with_name(baseline_path.stem + ".delta-lock")

    fsio.assert_no_collision({
        "Basis": baseline_path,
        "Neuer Export": new_path,
        "Delta": delta_path,
        "Textausgabe": text_path,
        "Sicherung": backup_path,
        "Journal": journal_path,
        "Sperre": lock_path,
    })

    plan.delta_path = delta_path
    plan.text_path = text_path
    plan.backup_path = backup_path
    plan.journal_path = journal_path
    plan.lock_path = lock_path
    return plan


# --------------------------------------------------------------------------- #
# Delta-Dokument
# --------------------------------------------------------------------------- #
def _project_list(messages: list[dict], profile: str, empty: frozenset[str],
                  header_session_id: str | None, only_visible: bool) -> list[dict]:
    out = []
    for message in messages:
        if only_visible and not compact_filter(message):
            continue
        out.append(project_message(message, profile, empty, header_session_id))
    return out


def build_delta_doc(plan: Plan, profile: str | None = None) -> dict:
    profile = profile or plan.profile
    empty_new = empty_field_names(plan.new_msgs)
    empty_old = empty_field_names(plan.old_msgs)
    header_new = plan.new_doc.get("session_id")
    header_old = plan.old_doc.get("session_id")
    only_visible = profile == "compact"
    comparison = plan.comparison

    added = _project_list(comparison.added, profile, empty_new, header_new, only_visible)

    changed = []
    for old_msg, new_msg, fields in comparison.changed:
        if only_visible and not compact_filter(new_msg):
            continue
        marker = (cmp_mod.is_tool_summary_marker(new_msg.get("content"), new_msg.get("tool_name"))
                  and not cmp_mod.is_tool_summary_marker(old_msg.get("content"), old_msg.get("tool_name")))
        changed.append({
            "key": cmp_mod.content_signature(new_msg)[:16],
            "changed_fields": fields,
            "reason": "tool_output_replaced_by_marker" if marker else "content_changed",
            "previous": project_message(old_msg, profile, empty_old, header_old),
            "current": project_message(new_msg, profile, empty_new, header_new),
        })

    metadata = []
    for old_msg, new_msg, fields in comparison.metadata_changed:
        if only_visible and not compact_filter(new_msg):
            continue
        metadata.append({
            "key": cmp_mod.content_signature(new_msg)[:16],
            "id": new_msg.get("id"),
            "message_uid": new_msg.get("message_uid"),
            "role": new_msg.get("role"),
            "fields": {name: {"old": old_msg.get(name), "new": new_msg.get(name)}
                       for name in fields},
        })

    removed = []
    for old_msg in comparison.removed:
        if only_visible and not compact_filter(old_msg):
            continue
        removed.append({
            "key": cmp_mod.content_signature(old_msg)[:16],
            "role": old_msg.get("role"),
            "timestamp": old_msg.get("timestamp"),
            "message_uid": old_msg.get("message_uid"),
            "id": old_msg.get("id"),
            "reason": "im neuen Export nicht enthalten"
                      + (" (verdichtet)" if comparison.compaction_detected else ""),
        })

    counts = comparison.counts
    fingerprint = hashlib.sha256(json.dumps({
        "schema": DELTA_SCHEMA,
        "tool": VERSION,
        "profile": profile,
        "baseline_sha": plan.baseline_sha,
        "new_sha": plan.new_sha,
        "counts": counts,
        "included": len(added),
        "changed": [[entry["key"], entry["changed_fields"]] for entry in changed],
        "metadata": [[entry["key"], sorted(entry["fields"])] for entry in metadata],
        "removed": [entry["key"] for entry in removed],
    }, sort_keys=True, default=str).encode("utf-8")).hexdigest()

    meta = {
        "tool": f"{TOOL} {VERSION}",
        "schema": DELTA_SCHEMA,
        "generated_at": _now(),
        "profile": profile,
        "profile_label": PROFILE_DOC[profile]["label"],
        "key_mode": comparison.key_mode,
        "fingerprint": fingerprint,
        "baseline": {
            "sha256": plan.baseline_sha,
            "exists": plan.baseline_exists,
            "messages": len(plan.old_msgs),
            "exported_at": plan.old_doc.get("exported_at"),
        },
        "new_export": {
            "sha256": plan.new_sha,
            "messages": len(plan.new_msgs),
            "exported_at": plan.new_doc.get("exported_at"),
        },
        "counts": {**counts, "included": len(added)},
        "identity": {
            "key_mode": comparison.key_mode,
            "id_unstable": comparison.id_unstable,
            "id_changes": comparison.id_changes,
            "identity_conflict": comparison.identity_conflict,
        },
        "compaction_detected": comparison.compaction_detected,
        "baseline_update": {
            "requested": plan.update_baseline,
            "allowed": plan.can_update_baseline,
            "reason": plan.blocked_reason,
        },
        "warnings": plan.warnings,
        "fields": {
            "kept": list(PROFILE_DOC[profile]["always"]),
            "conditional": list(PROFILE_DOC[profile]["if_present"]),
            "dropped": list(PROFILE_DOC[profile]["drop"]),
            "empty_in_export": sorted(empty_new),
        },
    }

    doc: dict = {"schema": DELTA_SCHEMA, "profile": profile}
    for key in ("exported_at", "session_id", "title"):
        if key in plan.new_doc:
            doc[key] = plan.new_doc[key]
    doc["message_count"] = len(added)
    doc["delta"] = meta
    doc["messages"] = added
    doc["changed_messages"] = changed
    doc["metadata_changed_messages"] = metadata
    doc["removed_messages"] = removed
    doc["tool_summary"] = dict(plan.tool_summary)
    return doc


def profile_sizes(plan: Plan) -> dict[str, int]:
    sizes = {}
    for profile in PROFILES:
        doc = build_delta_doc(plan, profile)
        sizes[profile] = len(fsio.encode_json(doc))
    return sizes


def build_text(plan: Plan, doc: dict | None = None) -> str:
    doc = doc or plan.delta_doc
    title = doc.get("title") or doc.get("session_id") or "Sitzung"
    meta = doc["delta"]
    lines = [f"# {title}", ""]
    lines.append(
        f"Profil: {meta['profile']} | neu: {meta['counts']['added']} | "
        f"geaendert: {meta['counts']['changed']} | entfernt: {meta['counts']['removed']} | "
        f"nur Zustand: {meta['counts']['metadata_changed']}"
    )
    lines.append("")
    if doc["messages"]:
        lines.append("## Neue Nachrichten")
        lines.append("")
        lines.extend(_render_messages(doc["messages"], plan.profile))
    if doc["changed_messages"]:
        lines.append("## Geaenderte Nachrichten (neuer Stand)")
        lines.append("")
        for entry in doc["changed_messages"]:
            hint = "" if entry["reason"] == "content_changed" else f" | {entry['reason']}"
            lines.append(f"<!-- Felder: {', '.join(entry['changed_fields'])}{hint} -->")
            lines.extend(_render_messages([entry["current"]], plan.profile))
    if doc.get("metadata_changed_messages"):
        lines.append("## Zustandsaenderungen")
        lines.append("")
        for entry in doc["metadata_changed_messages"]:
            changes = ", ".join(f"{name}: {value['old']} -> {value['new']}"
                                for name, value in entry["fields"].items())
            lines.append(f"- id {entry['id']}: {changes}")
        lines.append("")
    if doc.get("tool_summary", {}).get("replaced"):
        lines.append(f"> {doc['tool_summary']['note']}")
        lines.append("")
    if not doc["messages"] and not doc["changed_messages"] and not doc.get("metadata_changed_messages"):
        lines.append("_Keine neuen oder geaenderten Nachrichten._")
    return "\n".join(lines)


def _render_messages(messages: list[dict], profile: str) -> list[str]:
    lines = []
    for message in messages:
        role = message.get("role", "?")
        stamp = message.get("timestamp")
        if isinstance(stamp, (int, float)):
            try:
                stamp = datetime.fromtimestamp(stamp, tz=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M")
            except (OverflowError, OSError, ValueError):
                stamp = str(stamp)
        lines.append(f"### {role}" + (f" - {stamp}" if stamp else ""))
        lines.append("")
        text = message.get("content")
        if isinstance(text, list):
            parts = [block.get("text") for block in text
                     if isinstance(block, dict) and isinstance(block.get("text"), str)]
            text = "\n\n".join(parts) if parts else json.dumps(text, ensure_ascii=False)
        if not text and message.get("tool_calls"):
            text = "[Tool-Aufruf] " + json.dumps(message["tool_calls"], ensure_ascii=False)
        lines.append(str(text or ""))
        lines.append("")
    return lines


# --------------------------------------------------------------------------- #
# Verifikation
# --------------------------------------------------------------------------- #
def payload_fingerprint(doc: dict) -> str:
    """Semantischer Inhalt ohne fluechtige Felder (generated_at) und ohne Pfadangaben.

    Pfade und Dateinamen der Eingaben zaehlen nicht zum Inhalt: dasselbe Paar
    ergibt an jedem Ort dasselbe Delta. Altdeltas (<= 2.0.2) tragen noch ein
    `file`-Feld; es wird fuer den Vergleich ignoriert, damit sie wiederverwendbar
    bleiben.
    """
    clone = json.loads(json.dumps(doc, ensure_ascii=False, default=str))
    meta = clone.get("delta")
    if isinstance(meta, dict):
        for name in VOLATILE_META:
            meta.pop(name, None)  # Laufzeitangaben, keine Inhaltsaussage
        for section in ("baseline", "new_export"):
            part = meta.get(section)
            if isinstance(part, dict):
                part.pop("file", None)
    return hashlib.sha256(json.dumps(clone, sort_keys=True, ensure_ascii=False)
                          .encode("utf-8")).hexdigest()


def verify_payload(existing: dict, expected: dict, path: Path) -> None:
    if payload_fingerprint(existing) == payload_fingerprint(expected):
        return
    actual_counts = (existing.get("delta") or {}).get("counts") or {}
    expected_counts = expected.get("delta", {}).get("counts", {})
    if actual_counts != expected_counts:
        detail = f"Zaehler weichen ab ({actual_counts} != {expected_counts})"
    elif len(existing.get("messages", [])) != len(expected.get("messages", [])):
        detail = (f"Nachrichtenzahl im Delta weicht ab "
                  f"({len(existing.get('messages', []))} != {len(expected.get('messages', []))})")
    else:
        detail = "Inhalt einer Nachricht weicht ab"
    raise VerificationError(
        f"Vorhandenes Delta {path.name} stimmt nicht mit dem neu berechneten Inhalt ueberein "
        f"({detail}). Fingerprint allein genuegt nicht - es wird nicht uebernommen."
    )


def verify_delta(path: Path, expected_bytes: bytes, plan: Plan) -> list[str]:
    checks = []
    if not path.is_file():
        raise VerificationError(f"Delta wurde nicht geschrieben: {path}")
    actual = path.read_bytes()
    if actual != expected_bytes:
        raise VerificationError(
            f"Delta weicht von den erzeugten Daten ab ({len(actual)} vs. {len(expected_bytes)} Bytes)."
        )
    checks.append("bytes")
    doc = fsio.load_json(path)
    if doc.get("schema") != DELTA_SCHEMA:
        raise VerificationError("Delta hat ein unerwartetes Schema.")
    checks.append("parse")
    if doc.get("delta", {}).get("fingerprint") != plan.fingerprint:
        raise VerificationError("Fingerprint des Deltas passt nicht zum Plan.")
    checks.append("fingerprint")
    counts = doc.get("delta", {}).get("counts", {})
    if counts.get("added") != len(plan.comparison.added) or len(doc.get("messages", [])) != counts.get("included"):
        raise VerificationError(
            f"Nachrichtenzahlen im Delta stimmen nicht ({counts} vs. "
            f"{len(doc.get('messages', []))} geschrieben)."
        )
    checks.append("counts")
    return checks


def verify_inputs(plan: Plan) -> None:
    """Eingaben unmittelbar vor der Uebernahme erneut pruefen."""
    if plan.baseline_exists:
        if not plan.baseline_path.is_file():
            raise VerificationError("Die Basisdatei ist waehrend des Laufs verschwunden.")
        if fsio.sha256_file(plan.baseline_path) != plan.baseline_sha:
            raise VerificationError(
                "Die Basisdatei wurde waehrend des Laufs geaendert - keine Uebernahme. "
                "Bitte erneut starten."
            )
    if not plan.new_path.is_file() or fsio.sha256_file(plan.new_path) != plan.new_sha:
        raise VerificationError(
            "Der neue Export wurde waehrend des Laufs geaendert - keine Uebernahme. "
            "Bitte erneut starten."
        )


# --------------------------------------------------------------------------- #
# Ausfuehren
# --------------------------------------------------------------------------- #
@dataclass
class Result:
    plan: Plan
    delta_path: Path | None = None
    reused_delta: bool = False
    text_path: Path | None = None
    baseline_updated: bool = False
    backup_path: Path | None = None
    verified: list[str] = field(default_factory=list)
    blocked_reason: str | None = None
    nothing_to_do: bool = False

    @property
    def counts(self) -> dict[str, int]:
        return self.plan.counts


def _write_or_reuse_delta(plan: Plan, result: Result) -> Path:
    assert plan.delta_bytes is not None and plan.delta_doc is not None
    directory = plan.baseline_path.parent
    for _ in range(64):
        path = plan.delta_path
        assert path is not None
        if path.exists():
            existing = None
            try:
                existing = fsio.load_json(path)
            except SessionDeltaError:
                existing = None
            if (isinstance(existing, dict)
                    and (existing.get("delta") or {}).get("fingerprint") == plan.fingerprint):
                verify_payload(existing, plan.delta_doc, path)
                plan.delta_bytes = path.read_bytes()
                result.reused_delta = True
                result.verified.append("payload")
                return path
            plan.delta_path = fsio.next_versioned_path(directory, plan.baseline_path.stem, "delta")[0]
            continue
        try:
            fsio.write_new_exclusive(path, plan.delta_bytes)
            return path
        except FileExistsError:
            plan.delta_path = fsio.next_versioned_path(directory, plan.baseline_path.stem, "delta")[0]
    raise VerificationError("Kein freier Dateiname fuer das Delta gefunden (zu viele Kollisionen).")


def apply(plan: Plan) -> Result:
    result = Result(plan=plan, blocked_reason=plan.blocked_reason)
    if plan.nothing_to_do:
        result.nothing_to_do = True
        return result
    assert plan.delta_bytes is not None and plan.journal_path is not None and plan.lock_path

    with fsio.file_lock(plan.lock_path):
        verify_inputs(plan)
        journal = journal_mod.Journal.create(
            path=plan.journal_path,
            baseline=plan.baseline_path,
            baseline_sha=plan.baseline_sha,
            baseline_exists=plan.baseline_exists,
            new_export=plan.new_path,
            new_sha=plan.new_sha,
            delta=plan.delta_path,
        )
        try:
            delta_path = _write_or_reuse_delta(plan, result)
            journal.set("delta_written", delta={"path": str(delta_path.resolve()),
                                                "sha256": fsio.sha256_bytes(plan.delta_bytes)})

            result.verified += verify_delta(delta_path, plan.delta_bytes, plan)
            journal.set("delta_verified")

            if plan.text_path is not None:
                data = build_text(plan).encode("utf-8")
                if plan.text_path.exists():
                    if plan.text_path.read_bytes() != data:
                        raise VerificationError(
                            f"Textausgabe {plan.text_path.name} existiert bereits mit anderem Inhalt."
                        )
                else:
                    fsio.write_new_exclusive(plan.text_path, data)
                if plan.text_path.read_bytes() != data:
                    raise VerificationError("Textausgabe liess sich nicht verifizieren.")
                result.text_path = plan.text_path
                result.verified.append("text")

            if plan.update_baseline and plan.can_update_baseline:
                verify_inputs(plan)
                result.verified.append("inputs")
                if plan.baseline_exists:
                    backup_path = fsio.next_versioned_path(
                        plan.baseline_path.parent, plan.baseline_path.stem, "baseline")[0]
                    fsio.copy_atomic(plan.baseline_path, backup_path)
                    if fsio.sha256_file(backup_path) != plan.baseline_sha:
                        raise VerificationError("Sicherung der Basis liess sich nicht verifizieren.")
                    journal.set("backup_written", baseline={
                        **journal.data["baseline"], "backup": str(backup_path.resolve())})
                    result.backup_path = backup_path
                    result.verified.append("backup")
                fsio.copy_atomic(plan.new_path, plan.baseline_path)
                written_sha = fsio.sha256_file(plan.baseline_path)
                if written_sha != plan.new_sha:
                    raise VerificationError(
                        f"Basis hat nach dem Schreiben einen anderen Hash ({written_sha[:12]} != "
                        f"{plan.new_sha[:12]})."
                    )
                journal.set("baseline_replaced", baseline={
                    **journal.data["baseline"],
                    "backup": str(result.backup_path.resolve()) if result.backup_path else None,
                    "sha256_after": written_sha})
                fsio.load_json(plan.baseline_path)
                result.verified.append("baseline_sha")
                result.baseline_updated = True

            result.delta_path = delta_path
            journal.finish()
            return result
        except BaseException as exc:
            journal.data["error"] = f"{type(exc).__name__}: {exc}"
            journal.save()
            raise
