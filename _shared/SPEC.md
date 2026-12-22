# SessionDelta 2.1.0 — Spezifikation

Diese Datei beschreibt exakt, was das Programm prüft, wie es vergleicht, wie es schreibt und welche Felder in welchem Profil erhalten bleiben. Feldzahlen sind an 99 echten Hermes-Exporten gemessen (6 519 Nachrichten).

## 1. Erwartetes Exportschema

Ein Export ist ein JSON-Objekt mit `messages` (Liste). Wird `exported_at` **und** `session_id` gefunden, gilt er als Hermes-Export und wird strenger geprüft.

| Ebene | Prüfung | Folge |
|---|---|---|
| Wurzel | Objekt, `messages` ist Liste | Fehler → Abbruch |
| `session_id`, `exported_at` | String | Fehler → Abbruch |
| `message_count` | gleich `len(messages)` | Warnung |
| Nachricht | Objekt, `role` String, `content` String **oder Liste** oder Objekt, `timestamp` Zahl | Fehler → Abbruch |
| `id` | Ganzzahl | Warnung |
| `message_uid` | 32 Hexzeichen | Warnung |

`content` als Liste (34 von 6 519 Nachrichten) ist gültig (multimodale Blöcke `{"type": "text", "text": …}`).

**Befund:** `message_uid` ist nicht über die Lebensdauer einer Sitzung eindeutig. Hermes recycelt sie bei Verdichtung: die verdichtete Fassung trägt dieselbe `message_uid` wie die ersetzte Nachricht, aber eine neue `id`. In 6 der 99 Exporte kommen UIDs mehrfach vor.

## 2. Schlüsselwahl und Identitätsprüfung

Reihenfolge: `id` → `message_uid` → `uuid` → `message_id` → Inhalt. Ein Feld wird nur verwendet, wenn es in **allen** Nachrichten beider Exporte gefüllt ist. Mehrfach vorkommende Schlüssel werden vorkommensweise gezählt (`(wert, 0)`, `(wert, 1)`, …).

Nach dem Vergleich mit `id` folgt eine Identitätsprüfung anhand `message_uid`:

| Lage | Verhalten |
|---|---|
| IDs stimmen, UIDs stimmen | normal |
| **ID stimmt, `message_uid` weicht ab** | widersprüchliche Identität → `identity_conflict`, **keine** automatische Basisaktualisierung |
| ID weicht ab, `message_uid` gleich und in beiden Exporten eindeutig, ≥ 50 % der Basis zuordenbar | Umschaltung auf `message_uid`; die abweichende `id` wird als Zustandsänderung mit alt/neu übertragen, Hinweis im Delta |
| ID weicht ab, `message_uid` nicht eindeutig (Recycling) **und** es gibt gleichzeitig entfernte und neue Nachrichten | `identity_conflict` → keine automatische Basisaktualisierung |
| recycelte UID (mehrfach) steht gleichzeitig für eine entfernte und eine neue Nachricht, auch bei geändertem Inhalt und geänderter ID | `identity_conflict` → keine automatische Basisaktualisierung |
| keine `message_uid` vorhanden, aber identischer Inhalt + Rolle + Zeitstempel taucht unter anderer `id` auf | `identity_conflict` → keine automatische Basisaktualisierung |

Zusätzlich: doppelte Schlüssel im verwendeten Feld → Sperre; doppelte Werte in einem *nicht* verwendeten ID-Feld (recycelte UID) → nur Hinweis.

## 3. Was als „Inhalt“ gilt

Signatur = SHA-1 über alle Felder **außer**:

```
id, message_uid, session_id, timestamp, platform_message_id,
display_metadata, observed, active, compacted, token_count
```

Zustands- und Metadatenfelder (`observed`, `active`, `compacted`, `display_metadata`, `platform_message_id`, `token_count`) werden separat verglichen und als `metadata_changed` mit alt/neu geführt, nicht als Inhaltsänderung. Im UID-Modus zählt zusätzlich `id` als Metadatenfeld. Alles andere zählt als Inhalt — insbesondere `content`, `tool_calls`, `tool_name`, `tool_call_id`, `reasoning`, `reasoning_content`, `api_content`, `finish_reason`, `display_*`, `absorbed_message_uids`, `codex_message_items`.

## 4. Klassifikation

| Klasse | Definition | Im Delta |
|---|---|---|
| `added` | Schlüssel nur im neuen Export | `messages[]` |
| `changed` | Schlüssel in beiden, Inhaltssignatur verschieden | `changed_messages[]` mit `previous` und `current` |
| `metadata_changed` | nur Zustands-/ID-Felder verschieden | `metadata_changed_messages[]` mit alt/neu |
| `removed` | Schlüssel nur in der Basis | `removed_messages[]` (Kurzinfo) |
| `unchanged` | identisch | nur Zähler |

**Werkzeug-Marker.** Hermes ersetzt Tool-Ausgaben im Export durch kurze Platzhalter. Erkannt werden (einzeilig, ≤ 400 Zeichen, mit Größenangabe am Ende):

```
[read_file] read D:/x.py from line 1 (14,963 chars)
[execute_code] `...` (1 lines output)
[tool_call] calls=[...] (2,197 chars result)
[tool_describe] names=[...] (5,826 chars result)
[terminal] ran `...` -> exit 0, 1 lines output
[search_files] files search for '*' in D:/x -> 34 matches
[write_file] wrote to D:/x (11 lines)
[vision_analyze] 'Frage' (6,184 chars)
[Duplicate tool output — same content as a more recent call]
```

Ist der Werkzeugname der Nachricht bekannt, muss er zum Platzhalter passen; `[tool_call]` und `[tool_describe]` beschreiben den Aufruf und gelten für jedes Werkzeug. Dadurch lösen reguläre JSON-Ergebnisse oder mehrzeilige Ausgaben keinen Treffer aus.

Eine solche Ersetzung wird als `changed` mit `reason: "tool_output_replaced_by_marker"` geführt und in `tool_summary.replaced` gezählt. Der ursprüngliche Inhalt ist im Export nicht mehr enthalten und **nicht rekonstruierbar**; das steht als Hinweis im Delta.

**Verdichtung.** Fehlen Basis-Nachrichten im neuen Export und existiert dort eine Nachricht mit `compacted` und derselben `message_uid`, wird `compaction_detected: true` gesetzt. Ebenso, wenn eine gemeinsame Nachricht neu `compacted=1` trägt. Das ist unabhängig von der Marker-Erkennung.

**Kontinuität.** Die Basis-Nachrichten müssen im neuen Export in derselben relativen Reihenfolge vorkommen; sonst keine automatische Basisaktualisierung. Rückwärts laufende Zeitstempel erzeugen einen Hinweis.

## 5. Delta-Dokument (Schema `sessiondelta/delta-v2`)

```json
{
  "schema": "sessiondelta/delta-v2",
  "profile": "audit",
  "exported_at": "…", "session_id": "…", "title": "…",
  "message_count": 264,
  "delta": {
    "tool": "SessionDelta 2.1.0",
    "generated_at": "…",
    "fingerprint": "sha256:…",
    "key_mode": "id",
    "identity": {"key_mode": "id", "id_unstable": false, "id_changes": 0, "identity_conflict": false},
    "baseline":   {"sha256": "…", "exists": true, "messages": 46, "exported_at": "…"},
    "new_export": {"sha256": "…", "messages": 310, "exported_at": "…"},
    "counts": {"added": 264, "changed": 5, "removed": 0, "metadata_changed": 0,
               "unchanged": 41, "included": 264},
    "compaction_detected": false,
    "baseline_update": {"requested": true, "allowed": true, "reason": null},
    "warnings": [],
    "fields": {"kept": […], "conditional": […], "dropped": […], "empty_in_export": […]}
  },
  "messages": [ … neue Nachrichten … ],
  "changed_messages": [ {"key": "…", "changed_fields": ["content"],
                         "reason": "content_changed|tool_output_replaced_by_marker",
                         "previous": {…}, "current": {…}} ],
  "metadata_changed_messages": [ {"key": "…", "id": 0, "message_uid": "…", "role": "…",
                                  "fields": {"active": {"old": 1, "new": 0}}} ],
  "removed_messages": [ {"key": "…", "role": "…", "timestamp": 0, "message_uid": "…",
                         "id": 0, "reason": "…"} ],
  "tool_summary": {"replaced": 0, "in_added": 0, "note": "…nicht rekonstruierbar…"}
}
```

`counts.included` ist die Zahl der tatsächlich ausgelieferten Nachrichten; bei `compact` ist sie kleiner als `added`. Der `fingerprint` deckt Schema, Tool-Version, Profil, beide Datei-Hashes, Zähler und Schlüssel ab — er dient der **Wiedererkennung**, nicht als Integritätsnachweis (siehe Abschnitt 9).

**Pfadunabhängigkeit.** Pfade und Dateinamen der Eingaben stehen nicht im Delta; die Zuordnung läuft allein über `sha256`, `messages` und `exported_at`. Dasselbe Paar liefert damit an jedem Ort und unter jedem Namen dasselbe Delta (nur `generated_at` wechselt). Altdeltas mit `file`-Feld bleiben wiederverwendbar: `file` zählt nicht zum Payload.

## 6. Profile — exakte Feldregeln

### `full`
Alle Felder unverändert, byte-genau wie exportiert.

### `audit` (Standard)
**Immer erhalten:** `id`, `message_uid`, `role`, `timestamp`, `content`, `tool_name`, `tool_call_id`, `tool_calls`, `compacted`, `active`, `observed`, `platform_message_id`.

**Bedingt erhalten** (nur wenn gefüllt bzw. abweichend): `reasoning`, `finish_reason`, `absorbed_message_uids`, `tool_call_uids`, `tool_call_uid`, `codex_message_items`, `display_kind`, `display_content`, `display_commentary`, `display_reasoning`, `tool_call_labels`, `_compressed_summary`, `effect_disposition`, `api_content`, alle unbekannten Felder.

**Entfernt nur mit Beleg:**

| Feld | Bedingung | Umfang |
|---|---|---|
| `reasoning_content` | identisch mit `reasoning` | 1 641 von 1 685 |
| `reasoning_details` | alle Textblöcke zusammen exakt = `reasoning`; nur strukturelle Schlüssel (`type`, `format`, `index`, `text`) | 900 von 926 |
| `api_content` | identisch mit `content` | 0 von 12 |
| `session_id` (je Nachricht) | identisch zum Kopffeld | 6 519 |
| `display_metadata` | ausschließlich `gateway_input_owner`/`submission_id` | 87 KB (Rest bleibt) |
| `codex_reasoning_items` | JSON-String oder Liste; jeder Eintrag hat ausschließlich `type` und `encrypted_content` | 4,02 MB |
| Felder, die im gesamten Export leer sind | dynamisch (`token_count`) | — |

**Grundsatz:** `0`, `False`, `0.0` sind gültige Werte und werden nie als „leer“ behandelt. Nur `None`, `""`, `[]`, `{}` gelten als fehlend. `platform_message_id` und `observed` bleiben deshalb erhalten.

### `compact`
Nur `id`, `role`, `timestamp`, `content`; ausschließlich Rollen `user`/`assistant` mit nicht-leerem Text. Der Filter gilt **konsistent** für neue, geänderte, entfernte und zustandsgeänderte Nachrichten.

### Gemessene Größen (12 echte Paare mit Zuwachs)

| Profil | Summe | Anteil am Full-Delta |
|---|---|---|
| Full | 5 846 821 B | 100 % |
| Audit | 4 179 057 B | 71,5 % |
| Compact | 380 724 B | 6,5 % |

Bezogen auf den vollständigen neuen Export (8 898 678 B): Audit 47,0 %, Compact 4,3 %.

## 7. Einzel-Export kürzen (ohne zweiten Export)

Ein Export allein lässt sich nach denselben Profilregeln wie das Delta kürzen — `full > audit > compact` mit nur einer Datei. Es entsteht **kein Delta** und **kein Vergleich**: die vorliegende Datei wird gekürzt, die Originaldatei bleibt unangetastet (nie geschrieben; SHA-256 vor und nach dem Schreiben geprüft).

| Schritt | Regel |
|---|---|
| Eingabe | ein gültiger Export (kein Delta-Dokument); Profile `audit` oder `compact`; `full` kürzt nichts → Fehler (Exit 2) |
| Nachrichten | Projektion je Nachricht wie Abschnitt 6: `audit` behält alle Nachrichten und entfernt nur belegbar Leeres; `compact` behält nur sichtbare user-/assistant-Nachrichten mit Inhalt |
| Kopf | alle übrigen Top-Level-Felder der Quelle bleiben (`exported_at`, `session_id`, `title`, `session`, …); `message_count` = Anzahl der Nachrichten nach der Kürzung |
| Herkunft | `"profile": <zielprofil>` und `"derived_from": {"kind": "shrunk-export", "source_sha256": "…", "note": "Gekuerzter Einzel-Export, kein Delta; die Quelle bleibt unveraendert."}` — kein Pfad, kein Dateiname |
| Name | `<stem>.<profil>-vNNN.json` im Ordner der Quelle (`session.audit-v001.json`, `session.compact-v001.json`) — **kein** `delta` im Namen. Ein eigener Versions-Tag der Quelle wird nicht mitgeschleppt: `session.audit-v001.json` mit `compact` ergibt `session.compact-v001.json` |
| kein Überschreiben | exklusiv angelegt (`O_CREAT|O_EXCL`), vorhandene Namen nie ersetzt; ein vorhandener Export mit identischem Inhalt (byte-gleich) wird wiederverwendet |
| Warnung | bei jedem Lauf: „Einzel-Export ohne zweiten Export: es wird nur die vorliegende Datei gekürzt (kein Vergleich, kein Delta). Die Originaldatei bleibt unverändert.“ (CLI auf stderr, GUI im Bestätigungsdialog) |
| Verifikation | nach dem Schreiben: Bytes, JSON, Schema (Abschnitt 1), `profile`, `message_count`, Quell-Hash unverändert |
| nicht verwendet | Sperre, Journal, Sicherung, Basisersetzung — nichts davon greift, weil keine bestehende Datei verändert wird |
| Zielname | `--out PFAD` nur für eine nicht existierende Datei; Kollision mit der Quelle = Abbruch |

## 8. Pfade und Namen

| Rolle | Regel |
|---|---|
| Delta | `<basisstem>.delta-vNNN.json`, exklusiv angelegt (`O_CREAT|O_EXCL`), nie überschrieben |
| Text | `<basisstem>.delta-vNNN.md` (oder explizit; existierendes Ziel = Abbruch) |
| Sicherung | `<basisstem>.baseline-vNNN.json`, nie überschrieben |
| Journal | `<basisstem>.delta-journal.json`, nur während einer Transaktion |
| Sperre | `<basisstem>.delta-lock`, Betriebssystem-Sperre auf Byte 0 |
| Gekürzter Export | `<stem>.audit-vNNN.json` / `<stem>.compact-vNNN.json`, exklusiv wie das Delta, nie überschrieben (Abschnitt 7) |
| Temp | `tempfile.mkstemp` im Zielverzeichnis, danach `os.replace` |

Alle sechs Pfade werden vor jedem Schreiben paarweise verglichen (normierter Absolutpfad und `os.path.samefile`, unter Windows case-insensitiv).

Bei der Wiederverwendung entscheidet der Fingerprint, nicht der Name: Ein vorhandenes `*.delta-vNNN.json` im Ordner der Basis mit gleichem Fingerprint wird übernommen, auch wenn die Basisdatei umbenannt wurde.

## 9. Transaktion

| Zustand | Bedeutung |
|---|---|
| `prepared` | gesperrt, Eingaben geprüft, Journal angelegt |
| `delta_written` | Delta liegt auf Platte |
| `delta_verified` | Byte-Vergleich, Parse, Fingerprint und Zähler bestanden |
| `backup_written` | Sicherung existiert und ist hash-geprüft |
| `baseline_replaced` | Basis ersetzt, Hash geprüft |
| `done` | Journal entfernt (Erfolg) |

Ablauf in `apply()`:

1. Sperre auf `<basis>.delta-lock` (zweite Instanz → `BusyError`, Exit 6)
2. Eingaben prüfen (Existenz, SHA-256 von Basis und neuem Export)
3. Journal anlegen
4. Delta schreiben (exklusiv) oder vorhandenes wiederverwenden
5. **Payload-Vergleich** bei Wiederverwendung: das vorhandene Dokument wird ohne `generated_at`, ohne den Laufzeitblock `baseline_update` und ohne Pfadfeld `file` (Altdeltas) mit dem neu berechneten verglichen. Weicht es ab — etwa weil jemand Nachrichteninhalte geändert hat — wird abgebrochen, auch wenn der Fingerprint gleich ist
6. Delta zurücklesen: Bytes, Schema, Fingerprint, Zähler
7. Textausgabe schreiben und prüfen
8. **Eingaben erneut prüfen** (unmittelbar vor der Übernahme)
9. Sicherung anlegen, Basis atomar ersetzen, Hash prüfen, Basis erneut parsen

Scheitert ein Schritt, bleibt das Journal mit Fehlertext stehen. Der nächste Lauf verweigert die Arbeit, bis `--recover` gelaufen ist. `--recover` spielt die Sicherung nur zurück, wenn ihr Hash dem dokumentierten Stand **vor** der Transaktion entspricht.

## 10. Wann die Basis ersetzt wird

Ersetzt wird nur, wenn **alle** Bedingungen erfüllt sind:

1. Delta geschrieben und verifiziert,
2. Schlüsselmodus `id`, `message_uid` oder ein anderes eindeutiges ID-Feld — nicht `content`,
3. keine doppelten Schlüssel,
4. **kein Identitätskonflikt** (Abschnitt 2),
5. relative Reihenfolge der gemeinsamen Nachrichten erhalten,
6. gleiche `session_id` (oder `--force-session`),
7. Eingaben unverändert seit der Analyse,
8. nicht `--no-baseline-update`.

Andernfalls wird das Delta trotzdem geschrieben, die Basis bleibt unverändert, `baseline_update.allowed` steht auf `false`, und die CLI endet mit Code 3.

## 11. Grenzen

- Kein Textdiff innerhalb einer Nachricht: `changed_messages` liefert vorher/nachher vollständig.
- Nur `messages`-Listen; ChatGPT-Archive mit `mapping`-Baum werden nicht gelesen.
- Nach Verdichtung mit recycelten UIDs blockiert das Programm die automatische Basisaktualisierung (bewusst). `--force-baseline` überstimmt das.
- Bereits vor dem Export gekürzte Tool-Ergebnisse (Marker) können nicht rekonstruiert werden.
- Die Sperrdatei bleibt nach dem Lauf liegen (leer, ohne Wirkung).
- Sicherungen werden nicht rotiert.

### Bekannte Race-Condition

Zwischen der letzten Eingabeprüfung und dem atomaren Austausch der Basisdatei liegt ein sehr kurzes Fenster. Die Prüfung liest beide Dateien, vergleicht ihre SHA-256-Werte und ersetzt anschließend die Basis mit der Datei, die sie zuvor gelesen hat. Ändert ein fremdes Programm die Basis oder den neuen Export genau in diesem Fenster, kann die Basis anschließend einen Stand enthalten, der nicht exakt dem geprüften entspricht.

Die Sperrdatei schützt nur gegen andere SessionDelta-Instanzen, nicht gegen fremde Schreiber; abschließend lässt sich das ohne Dateisystem-Transaktion über zwei Dateien nicht ausschließen. Für den lokalen Einzelplatzbetrieb mit vollständigen Exportdateien ist das Fenster praktisch bedeutungslos, es bleibt aber eine theoretische Lücke.
