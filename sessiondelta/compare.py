"""Vergleich zweier Nachrichtenlisten.

Schluessel: bevorzugt die Datenbank-ID, dann message_uid, dann Inhalt.
Weichen numerische IDs ab, obwohl die message_uid dieselbe ist, wird das als
ID-Instabilitaet erkannt: eindeutig aufloesbar wird ueber die UID verglichen,
sonst bleibt die Basis unangetastet.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field

from .schema import SIG_EXCLUDE

# Felder, die im Audit-Profil erhalten bleiben, aber getrennt als
# Zustands-/Metadatenänderung geführt werden.
METADATA_FIELDS = ("observed", "active", "compacted", "display_metadata",
                   "platform_message_id", "token_count")

KEY_FIELDS = ("id", "message_uid", "uuid", "message_id")

# Hermes ersetzt Tool-Ausgaben im Export durch kurze Platzhalter, z. B.
#   [read_file] read D:/x.py from line 1 (14,963 chars)
#   [execute_code] `...` (1 lines output)
#   [tool_call] calls=[...] (2,197 chars result)
#   [tool_describe] names=['x'] (5,826 chars result)
#   [terminal] ran `...` -> exit 0, 1 lines output
#   [search_files] files search for '*' in D:/x -> 34 matches
#   [write_file] wrote to D:/x (11 lines)
#   [vision_analyze] 'Frage' (6,184 chars)
#   [Duplicate tool output — same content as a more recent call]
MARKER_PATTERN = re.compile(r"^\[\s*duplicate tool output[^\]]*\]$", re.IGNORECASE)
PLACEHOLDER_START = re.compile(r"^\[(?P<tool>[a-z][a-z0-9_]{2,30})\]\s")
PLACEHOLDER_END = re.compile(
    r"(?:\([\d.,]+\s*(?:chars|lines|matches)(?:\s+(?:result|output))?\)"
    r"|->\s*(?:exit\s+-?\d+,\s*\d+\s+lines?\s+output|\d+\s+matches))\s*$",
    re.IGNORECASE,
)
PLACEHOLDER_MAX_CHARS = 400
KNOWN_TOOLS = frozenset({"terminal", "execute_code", "read_file", "write_file", "search_files",
                         "vision_analyze", "tool_call", "tool_describe", "patch", "browser_exec"})
# Platzhalter, die den Aufruf statt des Werkzeugs beschreiben und deshalb bei
# jedem tool_name gueltig sind.
GENERIC_MARKERS = frozenset({"tool_call", "tool_describe"})


def is_tool_summary_marker(content, tool_name: str | None = None) -> bool:
    """Erkennt Platzhalter, die ein Tool-Ergebnis nachtraeglich ersetzen.

    Bewusst streng: einzeilig, hoechstens 400 Zeichen, beginnt mit [werkzeug]
    und endet mit einer Groessenangabe. Ist der Werkzeugname der Nachricht
    bekannt, muss er zum Platzhalter passen - das verhindert Treffer bei
    regulaeren Ausgaben, die zufaellig mit einer Klammer beginnen.
    """
    if not isinstance(content, str):
        return False
    text = content.strip()
    if not text or len(text) > PLACEHOLDER_MAX_CHARS or "\n" in text:
        return False
    if MARKER_PATTERN.match(text):
        return True
    start = PLACEHOLDER_START.match(text)
    if not start:
        return False
    name = start.group("tool")
    if tool_name:
        if name != tool_name and name not in GENERIC_MARKERS:
            return False
    elif name not in KNOWN_TOOLS:
        return False
    return bool(PLACEHOLDER_END.search(text))


@dataclass
class Comparison:
    key_mode: str
    added: list[dict] = field(default_factory=list)
    changed: list[tuple[dict, dict, list[str]]] = field(default_factory=list)
    removed: list[dict] = field(default_factory=list)
    metadata_changed: list[tuple[dict, dict, list[str]]] = field(default_factory=list)
    unchanged: int = 0
    warnings: list[str] = field(default_factory=list)
    continuity_ok: bool = True
    duplicate_keys: bool = False
    ambiguous: bool = False
    compaction_detected: bool = False
    id_unstable: bool = False
    id_changes: int = 0
    identity_conflict: bool = False

    @property
    def has_delta(self) -> bool:
        return bool(self.added or self.changed or self.removed or self.metadata_changed)

    @property
    def counts(self) -> dict[str, int]:
        return {
            "added": len(self.added),
            "changed": len(self.changed),
            "removed": len(self.removed),
            "metadata_changed": len(self.metadata_changed),
            "unchanged": self.unchanged,
        }


def _value(message: dict, field_name: str):
    value = message.get(field_name)
    return None if value in (None, "") else value


def pick_key_mode(old_msgs: list[dict], new_msgs: list[dict]) -> str:
    for candidate in KEY_FIELDS:
        if all(_value(m, candidate) is not None for m in old_msgs + new_msgs):
            return candidate
    return "content"


def content_signature(message: dict) -> str:
    payload = {k: v for k, v in message.items() if k not in SIG_EXCLUDE}
    blob = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()


def state_signature(message: dict, fields: tuple[str, ...] = METADATA_FIELDS) -> str:
    payload = {k: message.get(k) for k in fields}
    blob = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()


def differs_fields(old: dict, new: dict) -> list[str]:
    keys = set(old) | set(new)
    return sorted(k for k in keys if old.get(k) != new.get(k))


def keyed(messages: list[dict], mode: str) -> list[tuple[tuple, dict]]:
    """(Schluessel mit Vorkommensindex, Nachricht) - Duplikate bleiben getrennt."""
    seen: dict[str, int] = {}
    out = []
    for message in messages:
        if mode == "content":
            base = content_signature(message)
        else:
            base = str(_value(message, mode))
        occurrence = seen.get(base, 0)
        seen[base] = occurrence + 1
        out.append(((base, occurrence), message))
    return out


def compare(old_msgs: list[dict], new_msgs: list[dict]) -> Comparison:
    mode = pick_key_mode(old_msgs, new_msgs)
    result = _compare_with(old_msgs, new_msgs, mode)
    return _review_identity(result, old_msgs, new_msgs)


def _compare_with(old_msgs: list[dict], new_msgs: list[dict], mode: str,
                  extra_state: tuple[str, ...] = ()) -> Comparison:
    old_keyed = keyed(old_msgs, mode)
    new_keyed = keyed(new_msgs, mode)

    old_map = {k: (i, m) for i, (k, m) in enumerate(old_keyed)}
    new_map = {k: (i, m) for i, (k, m) in enumerate(new_keyed)}
    result = Comparison(key_mode=mode)

    # Reihenfolge des neuen Exports ist massgeblich (so wird das Delta gelesen).
    for key, new_msg in new_keyed:
        if key not in old_map:
            result.added.append(new_msg)
            continue
        old_msg = old_map[key][1]
        state_fields = METADATA_FIELDS + tuple(extra_state)
        if content_signature(old_msg) != content_signature(new_msg):
            result.changed.append((old_msg, new_msg, differs_fields(old_msg, new_msg)))
        elif state_signature(old_msg, state_fields) != state_signature(new_msg, state_fields):
            result.metadata_changed.append((old_msg, new_msg, differs_fields(old_msg, new_msg)))
        else:
            result.unchanged += 1

    for key, (old_index, old_msg) in old_map.items():
        if key not in new_map:
            result.removed.append(old_msg)

    common = [(i, new_map[k][0]) for i, (k, _) in enumerate(old_keyed) if k in new_map]
    result.continuity_ok = all(common[i][1] < common[i + 1][1] for i in range(len(common) - 1))
    if not result.continuity_ok:
        result.warnings.append(
            "Die Reihenfolge gemeinsamer Nachrichten hat sich geaendert "
            "(moeglich durch Verdichtung oder Neuaufbau des Exports)."
        )

    old_dupes = _count_dupes(old_keyed)
    new_dupes = _count_dupes(new_keyed)
    if old_dupes or new_dupes:
        result.duplicate_keys = True
        result.warnings.append(
            f"mehrdeutige Schluessel ({mode}): Basis {old_dupes}x, neuer Export {new_dupes}x "
            "mehrfach vorhanden"
        )

    for field_name in KEY_FIELDS:
        if field_name == mode:
            continue
        values = [str(m.get(field_name)) for m in new_msgs if m.get(field_name) not in (None, "")]
        distinct = len(set(values))
        if len(values) - distinct:
            result.warnings.append(
                f"{field_name} kommt im neuen Export {len(values) - distinct}x mehrfach vor "
                f"(Verdichtung/Recycling)."
            )

    if mode == "content":
        result.ambiguous = True
        result.warnings.append(
            "Kein eindeutiges ID-Feld in beiden Exporten - Vergleich nur ueber Inhalts-Hash."
        )

    compacted_changes = [(o, n) for o, n, _f in result.changed
                         if n.get("compacted") and not o.get("compacted")]
    compacted_changes += [(o, n) for o, n, _f in result.metadata_changed
                          if n.get("compacted") and not o.get("compacted")]
    if compacted_changes and not result.compaction_detected:
        result.compaction_detected = True
        result.warnings.append(
            f"{len(compacted_changes)} Nachricht(en) wurden im neuen Export verdichtet "
            "(compacted=1 bei unveraendertem Inhalt)."
        )

    if result.removed:
        removed_uids = {m.get("message_uid") for m in result.removed if m.get("message_uid")}
        replaced = [m for m in result.added
                    if m.get("compacted") and m.get("message_uid") in removed_uids]
        if replaced:
            result.compaction_detected = True
            result.warnings.append(
                f"{len(result.removed)} Nachricht(en) der Basis fehlen im neuen Export; "
                f"{len(replaced)} neue verdichtete Nachricht(en) tragen dieselbe message_uid."
            )

    return result


def _review_identity(result: Comparison, old_msgs: list[dict], new_msgs: list[dict]) -> Comparison:
    if result.key_mode != "id":
        return result
    if not (_all_have(old_msgs, "message_uid") and _all_have(new_msgs, "message_uid")):
        return _pair_by_content(result, old_msgs, new_msgs)

    # (1) Gleiche numerische id, aber andere message_uid: widerspruechliche Identitaet.
    if _unique(old_msgs, "id") and _unique(new_msgs, "id"):
        old_by_id = {m["id"]: m for m in old_msgs}
        new_by_id = {m["id"]: m for m in new_msgs}
        changed_uid = [i for i in set(old_by_id) & set(new_by_id)
                       if old_by_id[i].get("message_uid") != new_by_id[i].get("message_uid")]
        if changed_uid:
            result.id_unstable = True
            result.identity_conflict = True
            result.id_changes = max(result.id_changes, len(changed_uid))
            result.warnings.append(
                f"{len(changed_uid)} Nachricht(en) behalten ihre numerische id, tragen aber eine "
                "andere message_uid - widerspruechliche Identitaet, keine automatische "
                "Basisaktualisierung."
            )
            return result

    if _unique(old_msgs, "message_uid") and _unique(new_msgs, "message_uid"):
        old_by_uid = {m["message_uid"]: m for m in old_msgs}
        new_by_uid = {m["message_uid"]: m for m in new_msgs}
        common = set(old_by_uid) & set(new_by_uid)
        mismatched = [uid for uid in common
                      if old_by_uid[uid].get("id") != new_by_uid[uid].get("id")]
        if mismatched:
            result.id_unstable = True
            result.id_changes = len(mismatched)
            if len(common) >= max(1, int(0.5 * len(old_msgs))):
                switched = _compare_with(old_msgs, new_msgs, "message_uid", extra_state=("id",))
                switched.id_unstable = True
                switched.id_changes = len(mismatched)
                switched.warnings = result.warnings + [
                    f"{len(mismatched)} Nachricht(en) haben eine andere numerische id bei gleicher "
                    "message_uid - Zuordnung erfolgt ueber message_uid."
                ]
                return switched
            result.identity_conflict = True
            result.warnings.append(
                f"Nur {len(common)} von {len(old_msgs)} Nachrichten sind ueber die message_uid "
                "zuordenbar - Basis wird nicht automatisch ersetzt."
            )
            return result
        return result

    # (2) Recycling: dieselbe UID steht gleichzeitig fuer entfernte und neue Nachrichten.
    removed_uids = {m.get("message_uid") for m in result.removed}
    added_uids = {m.get("message_uid") for m in result.added}
    old_counts = Counter(m.get("message_uid") for m in old_msgs)
    new_counts = Counter(m.get("message_uid") for m in new_msgs)
    ambiguous = sorted(uid for uid in removed_uids & added_uids
                       if uid and (old_counts[uid] > 1 or new_counts[uid] > 1))
    if ambiguous or (result.added and result.removed):
        result.identity_conflict = True
        result.id_unstable = True
        result.id_changes = max(result.id_changes, len(ambiguous) or 1)
        if ambiguous:
            detail = (f"{len(ambiguous)} recycelte message_uid(s) stehen gleichzeitig fuer "
                      "entfernte und neue Nachrichten")
        else:
            detail = ("message_uid ist nicht eindeutig und es gibt gleichzeitig entfernte und "
                      "neue Nachrichten")
        result.warnings.append(
            f"{detail} - ohne eindeutige Zuordnung wird die Basis nicht automatisch ersetzt."
        )
    return result


def _pair_by_content(result: Comparison, old_msgs: list[dict], new_msgs: list[dict]) -> Comparison:
    """Ohne belastbare UID: identischer Inhalt mit anderer id ist ein Identitaetskonflikt."""
    if not (result.removed and result.added):
        return result

    def sig(message):
        return (content_signature(message), message.get("role"), message.get("timestamp"))

    buckets: dict[tuple, int] = {}
    for message in result.removed:
        key = sig(message)
        buckets[key] = buckets.get(key, 0) + 1
    paired = 0
    for message in result.added:
        key = sig(message)
        if buckets.get(key):
            buckets[key] -= 1
            paired += 1

    if paired:
        result.id_unstable = True
        result.identity_conflict = True
        result.id_changes = max(result.id_changes, paired)
        result.warnings.append(
            f"{paired} Nachricht(en) erscheinen mit anderer numerischer id, aber identischem "
            "Inhalt und Zeitstempel - ohne eindeutige message_uid keine sichere Zuordnung."
        )
    return result


def _all_have(messages: list[dict], field_name: str) -> bool:
    return bool(messages) and all(_value(m, field_name) is not None for m in messages)


def _unique(messages: list[dict], field_name: str) -> bool:
    values = [m.get(field_name) for m in messages]
    return len(values) == len(set(values))


def _count_dupes(items: list[tuple[tuple, dict]]) -> int:
    counts: dict[str, int] = {}
    for (base, occurrence), _ in items:
        counts[base] = max(counts.get(base, 0), occurrence + 1)
    return sum(c - 1 for c in counts.values())


def order_check(old_msgs: list[dict], new_msgs: list[dict]) -> list[str]:
    """Zeitstempel duerfen im neuen Export nicht rueckwaerts laufen."""
    warnings = []
    previous = None
    for index, message in enumerate(new_msgs):
        stamp = message.get("timestamp")
        if not isinstance(stamp, (int, float)):
            continue
        if previous is not None and stamp < previous - 1:
            warnings.append(
                f"Zeitstempel springt bei messages[{index}] rueckwaerts ({stamp:.0f} < {previous:.0f})"
            )
            break
        previous = stamp
    return warnings
