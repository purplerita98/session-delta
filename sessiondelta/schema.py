"""Schema-Validierung und Ausgabeprofile.

Die Profilregeln sind aus 99 echten Hermes-Exporten (6519 Nachrichten)
abgeleitet. Grundsatz: ein Feld wird nur entfernt, wenn der Verlust belegt
ist - nicht, weil sein Name technisch klingt.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from .errors import SchemaError

PROFILES = ("audit", "full", "compact")
DEFAULT_PROFILE = "audit"

HERMES_TOP_KEYS = ("exported_at", "session_id", "title", "session", "message_count", "messages")
VALID_ROLES = ("user", "assistant", "system", "tool")

# Felder, die jede Nachricht im Audit-Profil behaelt (auch wenn 0 oder False).
AUDIT_ALWAYS = ("id", "message_uid", "role", "timestamp", "content", "tool_name",
                "tool_call_id", "tool_calls", "compacted", "active", "observed",
                "platform_message_id")

# Felder, die nur behalten werden, wenn sie Inhalt tragen.
AUDIT_IF_PRESENT = ("reasoning", "finish_reason", "absorbed_message_uids", "tool_call_uids",
                    "tool_call_uid", "codex_message_items", "display_kind", "display_content",
                    "display_commentary", "display_reasoning", "tool_call_labels",
                    "_compressed_summary", "effect_disposition", "api_content")

# Technische Schluessel in display_metadata, die fuer sich keinen Inhalt tragen.
DISPLAY_METADATA_ROUTING = frozenset({"gateway_input_owner", "submission_id"})

COMPACT_KEEP = ("id", "role", "timestamp", "content")

# Vergleichssignatur: alles ausser diesen Feldern zaehlt als "Inhalt".
SIG_EXCLUDE = ("id", "message_uid", "session_id", "timestamp", "platform_message_id",
               "display_metadata", "observed", "active", "compacted", "token_count")

# Zustandsfelder, die sich im Betrieb aendern, ohne dass sich Inhalt aendert.
STATE_FIELDS = ("observed", "active", "compacted")

PROFILE_DOC = {
    "audit": {
        "label": "Audit (Standard)",
        "summary": "Fachlich relevante Nachrichten, Tool-Aufrufe, Tool-Ergebnisse, "
                   "Identifikatoren und Zustandsflags; nur belegt redundante Felder entfallen.",
        "always": AUDIT_ALWAYS,
        "if_present": AUDIT_IF_PRESENT,
        "drop": ("reasoning_content", "reasoning_details (nur bei Gleichheit)",
                 "api_content (nur bei Gleichheit)", "session_id (nur gleich dem Kopffeld)",
                 "codex_reasoning_items (nur verschluesselt)",
                 "display_metadata (nur Routing-Schluessel)",
                 "Felder, die im gesamten Export leer sind (dynamisch)"),
        "unknown_fields": "behalten",
        "rules": [
            "0 und False sind gueltige Werte und bleiben erhalten; nur None und leere "
            "Strings/Listen/Objekte gelten als fehlend",
            "reasoning_content nur bei Gleichheit mit reasoning entfernt (1 641 von 1 685)",
            "reasoning_details nur entfernt, wenn alle Textbloecke zusammen exakt "
            "reasoning ergeben (900 von 926; 19 enthalten verschluesselte Bloecke, 3 "
            "abweichenden Text, 4 sind leer)",
            "display_metadata bleibt, sobald ein Schluessel ausserhalb der reinen "
            "Gateway-Zuordnung vorkommt (z. B. reasoning_tokens, display_text, error)",
            "codex_reasoning_items bleibt, sobald ein Eintrag nicht ausschliesslich "
            "encrypted_content enthaelt",
            "platform_message_id, observed und token_count werden nicht pauschal verworfen",
        ],
    },
    "full": {
        "label": "Full",
        "summary": "Vollstaendige Nachrichtenobjekte, byte-genau wie exportiert.",
        "always": ("<alle Felder>",),
        "if_present": (),
        "drop": (),
        "unknown_fields": "behalten",
        "rules": ["keine Reduktion"],
    },
    "compact": {
        "label": "Compact",
        "summary": "Nur sichtbare Nutzer- und Assistant-Nachrichten mit Inhalt.",
        "always": COMPACT_KEEP,
        "if_present": (),
        "drop": ("alle uebrigen Felder",),
        "unknown_fields": "entfallen",
        "rules": [
            "Rollen user/assistant; system- und tool-Nachrichten entfallen",
            "Nachrichten mit leerem content entfallen",
            "gilt fuer neue, geaenderte, entfernte und zustandsgeaenderte Nachrichten",
        ],
    },
}


@dataclass
class Validation:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    is_hermes: bool = False
    roles: dict[str, int] = field(default_factory=dict)

    def require(self, context: str) -> None:
        if self.errors:
            joined = "\n  - ".join(self.errors[:12])
            more = f"\n  ... und {len(self.errors) - 12} weitere" if len(self.errors) > 12 else ""
            raise SchemaError(f"{context}: Export ungueltig:\n  - {joined}{more}")


def validate_export(doc: Any, context: str) -> Validation:
    """Prueft Struktur und - bei erkanntem Hermes-Export - das echte Schema."""
    result = Validation()
    if not isinstance(doc, dict):
        result.errors.append("Wurzel ist kein JSON-Objekt")
        return result

    messages = doc.get("messages")
    if messages is None:
        result.errors.append("Feld 'messages' fehlt")
        return result
    if not isinstance(messages, list):
        result.errors.append("Feld 'messages' ist keine Liste")
        return result

    result.is_hermes = bool(doc.get("exported_at") and doc.get("session_id"))
    if result.is_hermes:
        if not isinstance(doc.get("session_id"), str):
            result.errors.append("'session_id' ist kein String")
        if not isinstance(doc.get("exported_at"), str):
            result.errors.append("'exported_at' ist kein String")
        if "message_count" in doc and doc["message_count"] != len(messages):
            result.warnings.append(
                f"'message_count' ({doc['message_count']}) passt nicht zu messages ({len(messages)})"
            )
        unknown_top = [k for k in doc if k not in HERMES_TOP_KEYS and k not in ("schema", "profile", "derived_from", "delta", "changed_messages", "removed_messages", "metadata_changed_messages", "tool_summary")]
        if unknown_top:
            result.warnings.append(f"unbekannte Top-Level-Felder: {', '.join(unknown_top)}")

    for index, message in enumerate(messages):
        if not isinstance(message, dict):
            result.errors.append(f"messages[{index}] ist kein Objekt")
            continue
        role = message.get("role")
        if role is None:
            result.errors.append(f"messages[{index}]: 'role' fehlt")
        elif not isinstance(role, str):
            result.errors.append(f"messages[{index}]: 'role' ist kein String")
        else:
            result.roles[role] = result.roles.get(role, 0) + 1
            if result.is_hermes and role not in VALID_ROLES:
                result.warnings.append(f"messages[{index}]: unbekannte Rolle '{role}'")
        if "content" in message and not isinstance(message["content"], (str, list, dict, type(None))):
            result.errors.append(
                f"messages[{index}]: 'content' hat unerwarteten Typ "
                f"{type(message['content']).__name__}"
            )
        timestamp = message.get("timestamp")
        if timestamp is not None and not isinstance(timestamp, (int, float)):
            result.errors.append(f"messages[{index}]: 'timestamp' ist keine Zahl")
        if result.is_hermes:
            if not isinstance(message.get("id"), int):
                result.warnings.append(f"messages[{index}]: 'id' fehlt oder ist keine Ganzzahl")
            uid = message.get("message_uid")
            if not isinstance(uid, str):
                result.warnings.append(f"messages[{index}]: 'message_uid' fehlt")
            elif len(uid) != 32 or any(c not in "0123456789abcdef" for c in uid.lower()):
                result.warnings.append(f"messages[{index}]: 'message_uid' hat unerwartetes Format")
    return result


# --------------------------------------------------------------------------- #
# Reduktionsregeln
# --------------------------------------------------------------------------- #
def is_empty(value) -> bool:
    """Nur echte Leerwerte. 0 und False sind gueltige Werte."""
    if value is None:
        return True
    if isinstance(value, str):
        return value == ""
    if isinstance(value, (list, dict)):
        return len(value) == 0
    return False


def _parse_details(value) -> list | None:
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return None
        return parsed if isinstance(parsed, list) else None
    return value if isinstance(value, list) else None


def reasoning_details_redundant(message: dict) -> bool:
    """True nur, wenn die Details ausschliesslich Textbloecke enthalten, die
    zusammen exakt den Text von reasoning ergeben."""
    details = _parse_details(message.get("reasoning_details"))
    reasoning = message.get("reasoning")
    if not details or not isinstance(reasoning, str) or not reasoning.strip():
        return False
    texts = []
    # Strukturelle Schluessel (format, index) tragen keinen Inhalt; alles andere
    # gilt als zusaetzliche Information und verhindert das Entfernen.
    allowed = {"type", "format", "index", "text"}
    for block in details:
        if not isinstance(block, dict):
            return False
        if block.get("type") != "reasoning.text":
            return False
        if set(block) - allowed:
            return False
        text = block.get("text")
        if not isinstance(text, str):
            return False
        texts.append(text)
    return "".join(texts).strip() == reasoning.strip()


def display_metadata_is_technical(value) -> bool:
    return isinstance(value, dict) and set(value) <= DISPLAY_METADATA_ROUTING


def _parse_items(value) -> list | None:
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return None
        return parsed if isinstance(parsed, list) else None
    return value if isinstance(value, list) else None


def codex_items_are_encrypted(value) -> bool:
    """True nur, wenn jeder Eintrag ausschliesslich Typ und verschluesselten
    Inhalt traegt. Alles andere (z. B. Klartext, Signaturen, Metadaten) bleibt."""
    items = _parse_items(value)
    if not items:
        return False
    for item in items:
        if not isinstance(item, dict):
            return False
        if set(item) - {"type", "encrypted_content"}:
            return False
        if not isinstance(item.get("encrypted_content"), str) or not item["encrypted_content"]:
            return False
    return True


def project_message(message: dict, profile: str, empty_fields: frozenset[str],
                    header_session_id: str | None = None) -> dict:
    if profile == "full":
        return dict(message)

    if profile == "compact":
        out = {}
        for key in COMPACT_KEEP:
            if key in message:
                out[key] = message[key]
        out.setdefault("content", "")
        return out

    if profile != "audit":
        raise ValueError(f"unbekanntes Profil: {profile}")

    out: dict[str, Any] = {}
    for key, value in message.items():
        if key in empty_fields or is_empty(value):
            if key != "content":
                continue
        if key == "reasoning_content":
            reasoning = message.get("reasoning")
            if isinstance(reasoning, str) and reasoning == value:
                continue
        if key == "reasoning_details" and reasoning_details_redundant(message):
            continue
        if key == "api_content" and value == message.get("content"):
            continue
        if key == "session_id" and header_session_id is not None and value == header_session_id:
            continue
        if key == "display_metadata" and display_metadata_is_technical(value):
            continue
        if key == "codex_reasoning_items" and codex_items_are_encrypted(value):
            continue
        out[key] = value
    out.setdefault("content", "")
    return out


def empty_field_names(messages: list[dict]) -> frozenset[str]:
    """Felder, die in keiner Nachricht des Exports Inhalt tragen."""
    if not messages:
        return frozenset()
    filled: set[str] = set()
    seen: set[str] = set()
    for message in messages:
        for key, value in message.items():
            seen.add(key)
            if not is_empty(value):
                filled.add(key)
    return frozenset(seen - filled)


def compact_filter(message: dict) -> bool:
    if message.get("role") not in ("user", "assistant"):
        return False
    content = message.get("content")
    if isinstance(content, str):
        return bool(content.strip())
    return bool(content)


def describe_profiles() -> str:
    lines = []
    for name in ("audit", "full", "compact"):
        info = PROFILE_DOC[name]
        lines.append(f"{name}: {info['summary']}")
        if info["drop"]:
            lines.append(f"  bedingt entfernt: {', '.join(info['drop'])}")
        for rule in info["rules"]:
            lines.append(f"  - {rule}")
        lines.append("")
    return "\n".join(lines)
