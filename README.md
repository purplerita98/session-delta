# SessionDelta

Vergleicht zwei Hermes-Sitzungsexporte (JSON) und schreibt **nur den Zuwachs** in eine neue, versionierte Delta-Datei. Danach wird die Basisdatei atomar durch den neuen Export ersetzt — beim nächsten Lauf enthält das Delta wieder nur, was seither dazukam. Ein einzelner Export lässt sich außerdem ohne Vergleich nach `audit` oder `compact` kürzen. Alles deterministisch, ohne LLM, nur mit der Python-Standardbibliothek (tkinter für die Oberfläche).

*Deterministic delta tool for Hermes session exports: compares two exports, writes only the increment, replaces the baseline atomically, and can shrink a single export to `audit` or `compact` without touching the original. Binding rules: [`_shared/SPEC.md`](_shared/SPEC.md) (German).*

Gedacht für fortlaufende Exporte, die zur technischen Projektprüfung an ein Modell gehen: statt des ganzen Exports wandert nur der Zuwachs mit Profil *Audit* oder nur die sichtbare Unterhaltung mit Profil *Compact*.

## Programme

| Datei (nach dem Bau) | Zweck |
|---|---|
| `dist\SessionDelta.exe` | Kommandozeile für Skripte und Automatisierung |
| `dist\SessionDelta-GUI.exe` | Oberfläche mit Dateiauswahl, Profil, Vorschau, Bestätigung |

Die Programme werden **nicht mitgeliefert** (`dist/` ist gitignoriert): `_tools\build.ps1` erzeugt beide aus dem Quellcode in `dist\` (siehe [Selbst bauen](#selbst-bauen)); es sind Windows-Programme.

## Schnellstart

Zuerst bauen: `_tools\build.ps1` (siehe [Selbst bauen](#selbst-bauen)) — danach liegen beide Programme in `dist\`.

**GUI:** `SessionDelta-GUI.exe` starten → Basis-Export und neuen Export wählen → Profilkarte (Standard *Audit*, mit live berechneter Größe) → *Vorschau* → prüfen → *Delta erzeugen und Basis aktualisieren* → Bestätigungsdialog.

**CLI (zwei Exporte vergleichen):**

```powershell
.\dist\SessionDelta.exe "C:\pfad\zu\session.json" "C:\pfad\zu\export-neu.json"
```

**Erster Lauf** (Basis existiert noch nicht):

```powershell
.\dist\SessionDelta.exe "C:\pfad\zu\session.json" "C:\pfad\zu\export-neu.json" --first-run
```

**Einzelnen Export kürzen (ohne zweiten Export):** nur einen Export angeben und ein Kürzungsprofil wählen — die vorliegende Datei wird nach denselben Profilregeln gekürzt (`full > audit > compact`), ohne Vergleich:

```powershell
.\dist\SessionDelta.exe "C:\pfad\zu\session.json" --profile compact
```

> **Warnung:** Ohne zweiten Export wird nur die vorliegende Datei gekürzt (kein Vergleich, kein Delta). Die Originaldatei bleibt unverändert.

Das Ergebnis ist ein gültiger Export `<name>.audit-v001.json` bzw. `<name>.compact-v001.json` — kein `delta` im Namen, nie überschrieben, bei identischem Inhalt wiederverwendet. Vergleichs-Optionen (`--text`, `--no-baseline-update`, `--first-run`, `--allow-shrink`, `--force-session`, `--force-baseline`) gelten hier nicht, `--profile full` kürzt nicht (Exit 2). In der GUI genügt es, nur den Basis-Export zu wählen: der Knopf heißt dann „Export kürzen“, und der Bestätigungsdialog trägt die Warnung.

## Profile

| Profil | Inhalt |
|---|---|
| `audit` (Standard) | fachlich relevante Nachrichten, Tool-Aufrufe, Tool-Ergebnisse, IDs, Zustandsflags; Felder entfallen nur bei belegter Redundanz |
| `full` | vollständige Nachrichtenobjekte |
| `compact` | nur sichtbare Nutzer-/Assistant-Nachrichten mit Text |

Exakte Feldregeln: [`_shared/SPEC.md`](_shared/SPEC.md) §6. Gemessene Größen auf echten Exportpaaren: [reports/profile-sizing.md](reports/profile-sizing.md).

## Optionen

| Option | Wirkung |
|---|---|
| `--profile audit\|full\|compact` | Ausgabeprofil (Standard `audit`); beim Kürzen eines einzelnen Exports nur `audit` oder `compact` |
| `--out PFAD` | Zieldatei für das Delta bzw. den gekürzten Export (darf nicht existieren) |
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

## Regeln

Verbindlich ist [`_shared/SPEC.md`](_shared/SPEC.md): Exportschema (§1), Schlüsselwahl und Identität (§2), Inhaltsbegriff (§3), Klassifikation (§4), Delta-Schema (§5), Profile (§6), Einzel-Export kürzen (§7), Pfade und Namen (§8), Transaktion (§9), wann die Basis ersetzt wird (§10), Grenzen (§11). Dort stehen auch die Garantien des Werkzeugs — Kollisionsprüfung, kein Überschreiben, Idempotenz, Verifikation vor dem Ersetzen, Sicherung, Journal und Wiederherstellung, Sperre gegen Parallelbetrieb, pfadunabhängige Deltas. Welche Dateien neben der Basis entstehen, beschreibt §8.

Kurz: Jede Entscheidung hängt nur vom **Inhalt** der gelesenen Exporte ab; Pfade und Dateinamen der Eingaben stehen nicht im Delta.

## Selbst bauen

```powershell
.\_tools\build.ps1              # 130 Tests + beide Exes in dist\
.\_tools\build.ps1 -SkipTests   # nur bauen
```

Voraussetzungen: Windows, `py -3.13`, `pyinstaller`, `tkinter` (in Python enthalten). Die Anwendung selbst braucht zur Laufzeit keine Fremdpakete.

## Tests, Messung, Link-Prüfung

```powershell
py -3.13 -m unittest discover -s tests -v
py -3.13 -I _tools\links.py
py -3.13 _tools\measure.py "C:\pfad\zu\exports" --md reports\profile-sizing.md
```

Einen Standard-Datenordner gibt es nicht: `measure.py` verlangt den Exportordner als Pflichtargument. Die echten Exportpaare prüft die Suite nur, wenn der Ordner ausdrücklich genannt wird (`$env:SESSIONDELTA_REAL_DIR = "C:\pfad\zu\exports"`); ohne ihn werden diese Tests übersprungen. Letzte Prüfergebnisse: [reports/TESTBERICHT.md](reports/TESTBERICHT.md). Die GitHub-Actions aus [`.github/workflows/ci.yml`](.github/workflows/ci.yml) laufen Tests und Link-Prüfung unter Windows mit Python 3.13.

## Ordnerstruktur

Das Repository ist ein ICM-Arbeitsordner (Ordnerstruktur als Agenten-Architektur): Kataloge routen, Verträge beschreiben, Fabrik und Produkt sind getrennt.

```
AGENTS.md                  Einstieg für Agenten: wo was liegt, wohin bei welcher Aufgabe
CONTEXT.md                 Überblick: Fabrik, Produkt, Ablauf, Status
README.md                  diese Anleitung für Menschen
LICENSE                    MIT-Lizenz
_shared/                   Fabrik: verbindliche Regeln (SPEC.md)
_tools/                    Werkzeuge: build.ps1, measure.py, links.py, PyInstaller-Einstiege
sessiondelta/              Quellpaket (Vergleich, Profile, Transaktion, Kürzen, CLI, GUI)
tests/                     unittest-Suite (130 Tests)
reports/                   Produkt: Messwerte, Testbericht
.github/workflows/         CI: Tests und Link-Prüfung
build/, dist/              erzeugte Artefakte (gitignoriert)
```

Jeder Arbeitsordner hat eine eigene `CONTEXT.md` mit Inputs, Ablauf, Outputs und Check. Details: [AGENTS.md](AGENTS.md), [CONTEXT.md](CONTEXT.md).

## Lizenz

MIT — siehe [LICENSE](LICENSE). © 2026 purplerita98
