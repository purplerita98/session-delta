# Testbericht SessionDelta 2.0.2

Stand: 2026-11-26, 02:40 (Europe/Berlin). Alle Angaben stammen aus tatsächlich ausgeführten Läufen auf diesem Rechner. Nichts ist aus einem Plan abgeleitet.

## 1. Vorgehen: erst rot, dann grün

Für die neun Fehlerpunkte wurden zuerst Tests geschrieben (`tests/test_regressions.py`, 17 Tests). Erster Lauf gegen den damaligen Stand: **15 von 17 rot**, 2 grün (weil ein Fehler zufällig schon durch eine andere Prüfung abgefangen wurde). Danach wurde der Code korrigiert.

## 2. Automatisierte Tests

```
py -3.13 -m unittest discover -s tests
Ran 106 tests in 4.6s — OK
```

| Datei | Tests | Gegenstand |
|---|---|---|
| `tests/test_core.py` | 32 | Kodierung, atomares Schreiben, Versionierung, Kollisionen, Schema, Profile, Vergleich |
| `tests/test_pipeline.py` | 29 | Ablauf, Idempotenz, Sperren, Schreib-/Verifikationsfehler, Recovery, Textausgabe, CLI |
| `tests/test_regressions.py` | 17 | die neun Fehler der ersten Prüfrunde |
| `tests/test_regressions_202.py` | 15 | Platzhalter, Identität, Metadaten, Redundanz, Version (zweite Prüfrunde) |
| `tests/test_real_pairs.py` | 5 | echte Exportpaare, Kette, Verdichtungsfall |
| `tests/test_gui.py` | 8 | Fensteraufbau, Vorschau, Bestätigung, blockierter Fall, Profilkarten, Palette |

### Zuordnung Fehler → Test

| # | Fehler | Test |
|---|---|---|
| P0.1 | Wiederverwendetes Delta nur über Fingerprint geprüft | `test_tampered_delta_with_same_fingerprint_is_rejected`, `test_untouched_reused_delta_is_still_accepted` |
| P0.2 | Instabile numerische IDs nicht erkannt | `test_single_changed_id_is_resolved_via_uid`, `test_unresolvable_conflict_blocks_baseline_update`, `test_changed_id_without_uid_blocks` |
| P0.3 | Keine Sperre, Überschreiben bei Konkurrenz | `test_second_instance_is_refused`, `test_foreign_file_at_planned_path_is_not_overwritten` |
| P0.4 | Eingaben vor Übernahme nicht erneut geprüft | `test_changed_new_export_aborts_before_writing`, `test_changed_baseline_aborts` |
| P1.5 | `metadata_changed` ohne Inhalt | `test_metadata_changes_are_transferred_with_values` |
| P1.6 | `0`/`False` als leer behandelt | `test_zero_and_false_survive_audit` |
| P1.7 | `reasoning_details` pauschal entfernt | `test_reasoning_details_only_dropped_when_identical`, `test_display_metadata_with_content_is_kept`, `test_identifiers_are_kept` |
| P1.8 | Compact-Filter nur teilweise angewandt | `test_compact_filters_changed_and_removed_consistently` |
| P1.9 | Tool-Marker nicht von Verdichtung getrennt | `test_tool_summary_marker_is_reported_separately` |
| — | Export nur mit anderem `exported_at` | `test_only_exported_at_changed_is_noop` |

## 3. Was die Daten erzwungen haben

Zwei Annahmen aus 2.0 waren falsch und wurden an den echten Exporten widerlegt:

- **`reasoning_details` ist nicht durchgehend redundant.** Von 926 Vorkommen sind 900 inhaltlich identisch mit `reasoning` (entfernbar), 19 enthalten zusätzlich verschlüsselte Blöcke, 3 weichen ab, 4 sind leer. Die alten Regeln hätten 22 Nachrichten Information gekostet.
- **`display_metadata` ist nicht nur Routing.** Neben `gateway_input_owner`/`submission_id` enthält es `reasoning_tokens` (1 316x), `display_text` (32x), `title_preview` (26x), `error`/`error_surface`, `interrupted`. Die pauschale Entfernung war Informationsverlust.

Folge: Audit liegt jetzt bei 70,9 % des Full-Deltas statt 59,0 %. Das ist der Preis für Vollständigkeit; die Regeln stehen in `SPEC.md`.

## 4. Echte Exportpaare

Grundlage: 99 Exporte, 13 zeitlich aufeinanderfolgende Paare (neu hinzugekommen: die 46→264→310-Kette aus deiner Prüfung).

| Paar | Ergebnis |
|---|---|
| 46 → 310 | 264 neu, 5 geändert, 0 entfernt — **deckt sich exakt mit deiner unabhängigen Prüfung** |
| 90 → 296 | 206 neu, 5 geändert |
| 167 → 218 | 80 neu, 29 entfernt, 49 nur Zustand, Verdichtung erkannt |
| 14 → 73, 6 → 167 | Identitätskonflikt (recycelte UID) → Delta geschrieben, Basis **nicht** ersetzt |
| 310 → 310 | nur `exported_at` verschieden → kein Schreibvorgang |
| weitere 8 Paare | normale Zuwächse, Basis ersetzt |

## 5. Exe-Tests (separat, nach dem Build)

| Prüfung | Ergebnis |
|---|---|
| 46 → 310 | Exit 0, 264 neu / 5 geändert; Hinweis auf 1 ersetztes Tool-Ergebnis |
| Delta manipuliert, Fingerprint unverändert | Exit 4, Meldung „stimmt nicht mit dem neu berechneten Inhalt überein“ |
| Sperre durch zweiten Prozess | Exit 6, „Eine andere Instanz arbeitet gerade an dieser Basis“ |
| Echtes Konfliktpaar 14 → 73 | Exit 3, Basis-Hash unverändert, Delta trotzdem geschrieben |
| Nur `exported_at` geändert | Exit 0, „keine Änderung“, keine neue Datei |
| Nur `active` geändert | Exit 0, Delta mit `metadata_changed_messages` (`active: 1 → 0`) |

## 6. Manueller GUI-Durchlauf (Testkopien)

Durchgeführt an der fertigen `SessionDelta-GUI.exe`, mit echten Mausklicks und Tastatureingaben auf Kopien in `…\scratch\sd-walkthrough` (Basis 90 Nachrichten, neu 296).

1. Fenster auf den zweiten Monitor verschoben (um die laufende Arbeit nicht zu stören).
2. Profilkarte **Compact** angeklickt → Auswahl wechselte sichtbar.
3. Profilkarte **Audit** angeklickt → Auswahl wechselte sichtbar.
4. **Wählen** (Basis) → Windows-Dialog „Basis-Export wählen“ → Pfad eingefügt, Enter → Feld gefüllt.
5. **Wählen** (neu) → Dialog „Neuen Export wählen“ → Pfad eingefügt, Enter → Feld gefüllt.
6. **Vorschau** → 206 neu / 0 geändert / 0 entfernt / 296 gesamt; Karten zeigen 1.088.145 / 583.758 / 51.175 B; Status „Vorschau berechnet.“
7. **Delta erzeugen und Basis aktualisieren** → dunkler Dialog „Basisdatei ersetzen?“ mit gekürztem Pfad, Sicherung und Delta; Enter bestätigt.
8. Ergebnisansicht: „Fertig.“, Delta-Pfad, „Basis ersetzt, Sicherung session.baseline-v001.json“, Status „Fertig: 206 neu, Basis aktualisiert.“
9. Auf Platte geprüft: `session.json` 296 Nachrichten, `session.baseline-v001.json` 90, `session.delta-v001.json` vorhanden.

Ein Zwischenfall dabei: Beim ersten Versuch lag der Fokus beim Browser des Nutzers, zwei Klicks gingen ins Leere, einer öffnete versehentlich den Dialog für den neuen Export. Das ist kein Programmfehler, sondern der Preis dafür, auf einem aktiv benutzten Desktop zu klicken; nach dem Verschieben auf den zweiten Monitor lief der Durchlauf sauber.

## 7. Dateigrößen der Profile

`py -3.13 measure.py` über dieselben Paare (11 mit Zuwachs):

| Profil | Summe | Anteil am Full-Delta |
|---|---|---|
| Full | 5 846 821 B | 100 % |
| **Audit** | **4 179 057 B** | **71,5 %** |
| Compact | 380 724 B | 6,5 % |

Bezogen auf den vollständigen neuen Export (8 898 678 B): Audit 47,0 %, Compact 4,3 %.

## 8. Zweite Prüfrunde (Version 2.0.2)

Fünf Punkte, 15 gezielte Regressionstests (`tests/test_regressions_202.py`). Den alten Zustand habe ich am echten Paar gemessen: mit der Erkennung aus 2.0.0 war `tool_summary.replaced = 1` statt 10, die übrigen Punkte waren durch die vorhandenen Tests nicht abgedeckt.

**1. Tool-Platzhalter.** Bisher wurde nur `[Duplicate tool output …]` erkannt. Jetzt werden die tatsächlich beobachteten Formen von `read_file`, `execute_code`, `tool_call`, `tool_describe`, `terminal`, `search_files`, `write_file` und `vision_analyze` erkannt. Im echten Paar 310 → 483 sind damit alle zehn historischen Ersetzungen erfasst: **42.860 → 808 Zeichen**, `tool_summary.replaced = 10`, Warnung „nicht rekonstruierbar“ im Delta. Fünf weitere Platzhalter stecken schon in neuen Nachrichten (`in_added = 5`). Fehltreffer sind ausgeschlossen durch drei Bedingungen: einzeilig, höchstens 400 Zeichen, Größenangabe am Ende, und — wenn die Nachricht einen Werkzeugnamen trägt — Namensgleichheit (`[tool_call]`/`[tool_describe]` gelten generisch).

**2. Identität.** Neu geprüft: gleiche numerische `id` mit abweichender `message_uid` (widersprüchlich → Sperre) und recycelte UIDs, die gleichzeitig für entfernte und neue Nachrichten stehen (auch bei geändertem Inhalt und geänderter ID → Sperre). Beide Fälle blockieren die automatische Basisaktualisierung.

**3. Metadaten.** `display_metadata`, `platform_message_id` und `token_count` werden jetzt als Metadaten verglichen und mit alt/neu übertragen, statt unsichtbar zu bleiben.

**4. Redundanz.** `reasoning_details` fällt nur noch weg, wenn alle Blöcke ausschließlich strukturelle Schlüssel (`type`, `format`, `index`, `text`) tragen und der Text exakt `reasoning` entspricht. `codex_reasoning_items` wird jetzt als JSON-String geparst und nur entfernt, wenn jeder Eintrag ausschließlich `type` und `encrypted_content` enthält — vorher blieb das Feld wegen des Strings immer stehen.

**5. Version.** 2.0.2 in `pipeline.py`, im CLI-Output, im GUI-Titel, in den Delta-Metadaten und in den Windows-Dateieigenschaften beider EXEs (`FileVersion`/`ProductVersion` per PowerShell geprüft).

Referenzlauf 310 → 483 mit der Exe: 173 neu, 10 geändert, 0 entfernt, 0 nur Zustand — deckungsgleich mit der unabhängigen Prüfung; Basis-SHA vorher/nachher geprüft.

## 9. Nicht geprüft / offene Grenzen

- Kein Test auf Netzlaufwerken, OneDrive-Platzhaltern oder gesperrten Dateien durch Fremdprogramme.
- Keine echten Rechtefehler (nur injizierte Schreibfehler).
- Nebenläufigkeit wurde mit zwei Prozessen geprüft (Sperre + exklusives Anlegen), nicht mit Dauerlast über viele Minuten.
- Die Sperrdatei bleibt nach dem Lauf liegen.
- Sicherungen werden nicht rotiert.
- Bei verdichteten Sitzungen mit recycelten UIDs blockiert die Basisaktualisierung bewusst; der Nutzer muss mit `--force-baseline` eingreifen.
- Ein Klick-Durchlauf mit absichtlich falschen Dateien (Abbruchzweig) wurde nur programmatisch getestet, nicht mit der Maus.
- **Bekannte Race-Condition:** Zwischen der letzten Eingabeprüfung und dem atomaren Austausch der Basis liegt ein kurzes Fenster. Ein fremdes Programm, das genau dann schreibt, kann einen Stand hinterlassen, der nicht exakt dem geprüften entspricht. Die Sperre wirkt nur gegen andere SessionDelta-Instanzen. Für den lokalen Einzelplatzbetrieb ist das praktisch bedeutungslos, aber nicht vollständig ausschließbar.
