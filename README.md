# SessionDelta 2.0.2

Vergleicht zwei Hermes-Sitzungsexporte (JSON) und schreibt **nur den Zuwachs** in eine neue, versionierte Delta-Datei. Danach wird die Basisdatei durch den neuen Export ersetzt — beim nächsten Lauf enthält das Delta wieder nur das, was seither dazukam. Alles deterministisch, ohne LLM.

Gedacht für fortlaufende Exporte, die zur technischen Projektprüfung an ChatGPT gehen: statt des ganzen Exports (bei den Testpaaren im Schnitt 607 KB) wandert nur der Zuwachs mit Profil *Audit* (270 KB) oder *Compact* (46 KB).

## Programme

| Datei | Zweck |
|---|---|
| `dist\SessionDelta.exe` | Kommandozeile für Skripte und Automatisierung |
| `dist\SessionDelta-GUI.exe` | Oberfläche mit Dateiauswahl, Profil, Vorschau, Bestätigung |

## Schnellstart

**GUI:** `SessionDelta-GUI.exe` doppelklicken → Basis-Export und neuen Export wählen → Profilkarte (Standard *Audit*, mit live berechneter Größe) → *Vorschau* → prüfen → *Delta erzeugen und Basis aktualisieren* → dunkler Bestätigungsdialog.

Die Oberfläche ist auf Nachtbetrieb ausgelegt: gedämpftes Dunkelgrau (#101215), kein reines Weiß, ein einziger ruhiger Akzent (#8FB6AB), Zahlenfarben nur wenn es etwas zu zählen gibt, und ein eigener dunkler Bestätigungsdialog statt des weißen Systemdialogs.

**PowerShell:**

```powershell
& "D:\Open-Webui\tools\session-delta\dist\SessionDelta.exe" `
  "D:\Open-Webui\session reports\session.json" `
  "C:\Users\purple\Downloads\export-neu.json"
```

**Erster Lauf** (Basis existiert noch nicht):

```powershell
& "D:\Open-Webui\tools\session-delta\dist\SessionDelta.exe" `
  "D:\Open-Webui\session reports\session.json" `
  "C:\Users\purple\Downloads\export-neu.json" --first-run
```

## Ausgabeprofile (Standard: Audit)

| Profil | Inhalt | Anteil am Full-Delta (gemessen, 12 echte Paare) |
|---|---|---|
| `audit` | fachlich relevante Nachrichten, Tool-Aufrufe, Tool-Ergebnisse, IDs, Zustandsflags | 71,5 % (28,5 % kleiner) |
| `full` | vollständige Nachrichtenobjekte | 100 % |
| `compact` | nur sichtbare Nutzer-/Assistant-Nachrichten mit Text | 6,5 % (93,5 % kleiner) |

Bezogen auf den vollständigen neuen Export sind es 47,0 % (Audit) bzw. 4,3 % (Compact). Audit ist seit 2.1 größer als vorher, weil Felder nur noch bei belegter Redundanz entfallen (Details in SPEC.md). Feldgenaue Begründung: [SPEC.md](SPEC.md), Messwerte: [reports/profile-sizing.md](reports/profile-sizing.md).

## Was garantiert ist

1. **Keine Pfadkollision.** Basis, neuer Export, Delta, Textausgabe, Sicherung und Journal werden paarweise geprüft (auch case-insensitiv). Kollision = Abbruch vor jedem Schreibzugriff.
2. **Kein Überschreiben.** Jedes nichtleere Delta bekommt einen neuen Namen `session.delta-v001.json`, `-v002`, … Vorhandene Deltas werden nie ersetzt.
3. **Idempotenz.** Ein Lauf mit identischen Exporten ändert weder Deltas noch Sicherungen (Dateigröße, mtime, Hash unverändert). Gibt es für denselben Stand schon ein Delta, wird es wiederverwendet statt neu geschrieben.
4. **Verifikation vor dem Ersetzen.** Nach dem Schreiben wird das Delta von Platte zurückgelesen: Byte-Vergleich, JSON-Parse, Schema, Fingerprint, Nachrichtenzahlen. Erst dann wird die Basis angefasst — und danach ihr Hash geprüft.
5. **Sicherung, nie überschrieben.** Vor jedem Ersetzen entsteht `session.baseline-v001.json` (nummeriert, unveränderlich).
6. **Journal + Wiederherstellung.** Jede Transaktion hat ein Journal mit Zustand und Hashes. Bricht sie ab, blockiert es den nächsten Lauf und `--recover` stellt die Basis aus der Sicherung wieder her.
7. **Sperre gegen Parallelbetrieb.** Eine Betriebssystem-Sperre auf `<basis>.delta-lock` verhindert zwei gleichzeitige Läufe auf derselben Basis (Exit-Code 6). Sie fällt bei einem Absturz automatisch weg.
8. **Kein Überschreiben unter Konkurrenz.** Deltas entstehen exklusiv (`O_CREAT|O_EXCL`); existiert der geplante Name bereits, wird die nächste Version genommen.
9. **Wiederverwendete Deltas werden inhaltlich geprüft.** Ein gespeicherter Fingerprint reicht nicht: der vorhandene Payload wird gegen den neu berechneten verglichen. Manipulierte Inhalte führen zum Abbruch (Exit-Code 4).
10. **Eingaben werden vor der Übernahme erneut geprüft.** Ändert sich Basis oder neuer Export während des Laufs, wird nicht ersetzt.
11. **Identitätskonflikte werden erkannt.** Weichen numerische IDs ab, obwohl die `message_uid` gleich ist, wird über die UID zugeordnet (mit Hinweis). Ist das nicht eindeutig möglich (Hermes recycelt UIDs), bleibt die Basis unangetastet.
12. **Strenge Kodierung.** UTF-8/UTF-16 mit BOM werden gelesen; alles andere führt zu einem Fehler statt zu stillschweigender Zeichenersetzung.
13. **Keine automatische Basisaktualisierung bei Unsicherheit:** mehrdeutige IDs, Identitätskonflikte, reine Inhalts-Hashes, verletzte Reihenfolge oder fremde `session_id` ⇒ Delta ja, Basis nein (Exit-Code 3).

## Dateien im Ordner der Basis

```
session.json                  Basis (wird ersetzt)
session.delta-v001.json       Delta, unveränderlich
session.delta-v001.md         optionaler Textauszug (--text)
session.baseline-v001.json    Sicherung des Stands vor der Ersetzung
session.delta-journal.json    nur während einer Transaktion / nach Abbruch
session.delta-lock            Sperrdatei gegen Parallelbetrieb (bleibt liegen)
```

## Optionen

| Option | Wirkung |
|---|---|
| `--profile audit\|full\|compact` | Ausgabeprofil (Standard `audit`) |
| `--text [PFAD]` | zusätzlich Markdown mit neuem und geändertem Text |
| `--no-baseline-update` | Delta schreiben, Basis unverändert lassen |
| `--first-run` | Basis darf fehlen, alles gilt als neu |
| `--allow-shrink` | Vergleich zulassen, wenn der neue Export kürzer ist |
| `--force-session` | verschiedene `session_id` zulassen |
| `--force-baseline` | Sicherheitssperre bei mehrdeutigen IDs überstimmen |
| `--recover [PFAD]` | verwaistes Journal prüfen, Basis bei Bedarf wiederherstellen |
| `--describe-profiles` | Feldregeln der Profile ausgeben |
| `--json` | maschinenlesbare Ausgabe |
| `--quiet` | nur Fehler auf stderr |

Exit-Codes: `0` Erfolg (auch „keine Änderung“), `2` Eingabe-/Schemafehler, `3` unsicher (Basis nicht ersetzt), `4` Verifikation fehlgeschlagen, `5` Dateizugriff, `6` andere Instanz arbeitet an derselben Basis.

## Grenzen

- Verglichen wird pro Nachricht, nicht innerhalb einer Nachricht. Eine geänderte Nachricht landet vollständig im Abschnitt `changed_messages` (`previous` und `current`), nicht als Textdiff.
- ChatGPT-Komplettarchive (`mapping`-Struktur) sind nicht abgedeckt; erwartet wird eine `messages`-Liste.
- Wird die Basis ersetzt, während ein anderes Programm sie offen hält, kann Windows den atomaren Austausch ablehnen — dann bleibt die Basis unverändert und das Journal stehen.
- Sicherungen werden nicht automatisch rotiert; bei täglichen Exporten sammeln sie sich an.
- **Bekannte Grenze:** Zwischen der letzten Eingabeprüfung und dem atomaren Austausch der Basis liegt ein Mikrosekundenfenster. Ändert ein anderes Programm die Datei genau in diesem Moment, kann die Basis den älteren Stand enthalten. Die Sperre schützt nur gegen andere SessionDelta-Instanzen, nicht gegen fremde Schreiber.
- Die GUI hat kein Drag & Drop (kein Zusatzpaket); Dateien werden über den Dialog gewählt.

## Selbst bauen

```powershell
cd D:\Open-Webui\tools\session-delta
.\build.ps1              # 106 Tests + beide Exes
.\build.ps1 -SkipTests   # nur bauen
```

Voraussetzungen: `py -3.13`, `pyinstaller`, `tkinter` (in Python enthalten).

## Tests und Messung

```powershell
py -3.13 -m unittest discover -s tests -v
py -3.13 measure.py --md reports/profile-sizing.md --json reports/profile-sizing.json
```

Ergebnisse der letzten Prüfung: [TESTBERICHT.md](TESTBERICHT.md).
