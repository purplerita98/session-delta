# SessionDelta

Nur der Zuwachs zählt: SessionDelta vergleicht zwei Hermes-Sitzungsexporte (JSON) und schreibt **ausschließlich das, was dazugekommen ist**, in eine neue Delta-Datei. Die bisherige Basis wird danach — mit versionierter Sicherung — durch den neuen Export ersetzt. Beim nächsten Lauf enthält das Delta wieder nur, was seither dazukam.

*Deterministic delta tool for Hermes session exports (Windows): compares two exports, writes only the increment, replaces the baseline atomically with a versioned backup. Binding rules: [`_shared/SPEC.md`](_shared/SPEC.md) (German).*

## Wofür — für wen

Sie exportieren eine Hermes-Sitzung fortlaufend und geben die Exporte zur technischen Prüfung an ein Modell weiter? Dann muss nicht jedes Mal der ganze Export mitwandern:

- **Profil *Audit*** (Standard): fachlich relevante Nachrichten plus Tool-Aufrufe, IDs und Zustandsflags — das, was zur Prüfung gehört.
- **Profil *Compact***: nur die sichtbare Unterhaltung (Sie und der Assistent) — für den schnellen Blick.
- **Einzelnen Export kürzen**: Auch ohne Vergleich lässt sich ein einzelner Export nach denselben Regeln auf `audit` oder `compact` eindampfen. Die Originaldatei bleibt dabei immer unverändert.

Alles läuft **lokal und deterministisch, ohne LLM**; zur Laufzeit braucht das Programm keine Fremdpakete.

## Voraussetzungen

- **Windows**, zwei Sitzungsexporte als JSON: der ältere als **Basis-Export**, der neuere als **neuer Export** (er enthält die Basis plus den Zuwachs).
- Die Programme liegen **nicht** fertig im Repository (`dist/` ist gitignoriert) — sie werden einmalig aus dem Quellcode gebaut (siehe [Selbst bauen](#selbst-bauen)). Zum Bauen: `py -3.13`, `pyinstaller`, `tkinter` (in Python enthalten).

## Programme

| Datei (nach dem Bau in `dist\`) | Zweck |
|---|---|
| `SessionDelta.exe` | Kommandozeile für Skripte und Automatisierung |
| `SessionDelta-GUI.exe` | Oberfläche mit Dateiauswahl, Profilkarten, Vorschau, Bestätigung |

## Oberfläche: Schritt für Schritt

![SessionDelta-Oberfläche: Dateiauswahl, Profilkarten, Zähler, Vorschau und Aktionsknöpfe](docs/gui-uebersicht.png)

1. **Starten:** `SessionDelta-GUI.exe` öffnen. Die dunkle Oberfläche zeigt oben die Dateiauswahl, darunter die drei Profilkarten, dann die Zähler **neu / geändert / entfernt / gesamt**, ein Detailfeld und unten die Aktionszeile.
2. **Dateien wählen:** Über **Wählen** den **Basis-Export** (älterer Stand) und den **neuen Export** (aktueller Stand) auswählen. Wer nur den Basis-Export wählt, kürzt einen einzelnen Export (siehe [Einzelnen Export kürzen](#einzelnen-export-kürzen-ohne-vergleich)) — der Aktionsknopf heißt dann „Export kürzen“.
3. **Profil wählen:** Auf eine Profilkarte klicken — *Full* (alles, byte-genau wie exportiert), *Audit* (relevant für die Prüfung, Technisches entfällt) oder *Compact* (nur sichtbare Nachrichten von Ihnen und dem Assistenten). Die Größen werden live berechnet.
4. **Vorschau prüfen:** **Vorschau** klicken. Die Zählerzeile zeigt den Zuwachs (neu / geändert / entfernt / gesamt), das Detailfeld den Inhalt. Solange nichts berechnet ist, steht dort „Noch nichts berechnet.“.
5. **Erzeugen und bestätigen:** Das Häkchen **„Basis aktualisieren (mit versionierter Sicherung)“** entscheidet, ob die Basis ersetzt wird (Häkchen gesetzt) oder unverändert bleibt. Der Knopf heißt entsprechend **„Delta erzeugen und Basis aktualisieren“** bzw. **„Delta erzeugen (Basis unverändert)“**. Ein dunkler Bestätigungsdialog fasst zusammen — erst danach wird geschrieben. Die Statuszeile meldet „Bereit.“ bzw. „Vorschau berechnet.“.

## Kommandozeile: der Normalfall

```powershell
.\dist\SessionDelta.exe "C:\pfad\zu\session.json" "C:\pfad\zu\export-neu.json"
```

So sieht eine erfolgreiche Ausgabe aus (Beispiel: 4 Nachrichten in der Basis, 6 im neuen Export; `--no-baseline-update`, damit die Basis unverändert bleibt):

```text
SessionDelta 2.1.0 - Profil audit
  Basis        : basis.json  (4 Nachrichten)
  Neuer Export : neu.json  (6 Nachrichten)
  Schluessel   : id
  Zuwachs      : 2 neu, 0 geaendert, 0 entfernt, 0 nur Zustand
  Uebertragen  : 2 Nachrichten im Delta (Profil audit)
  Delta        : basis.delta-v001.json  (3748 Bytes)
  Groessen     : audit=3748 B | full=3911, compact=2595
  Basis        : unveraendert (auf Wunsch)
  Verifiziert  : bytes, parse, fingerprint, counts
```

Jede Zeile sagt, was passiert ist: wie groß beide Stände sind, was sich verändert hat, welche Datei geschrieben wurde (mit Byte-Größe aller drei Profile zum Vergleich) und was geprüft wurde. Ohne `--no-baseline-update` wird die Basis ersetzt — dann steht dort stattdessen die Zeile `Basis ersetzt: ja, Sicherung …`.

**Erster Lauf** (es gibt noch keine Basis, alles gilt als neu):

```powershell
.\dist\SessionDelta.exe "C:\pfad\zu\session.json" "C:\pfad\zu\export-neu.json" --first-run
```

## Einzelnen Export kürzen (ohne Vergleich)

Nur **einen** Export angeben — er wird nach denselben Profilregeln gekürzt (`full > audit > compact`), ohne Vergleich und ohne Delta:

```powershell
.\dist\SessionDelta.exe "C:\pfad\zu\session.json" --profile compact
```

> **Warnung:** Ohne zweiten Export wird nur die vorliegende Datei gekürzt (kein Vergleich, kein Delta). Die Originaldatei bleibt unverändert.

Das Ergebnis ist ein gültiger Export `<name>.audit-v001.json` bzw. `<name>.compact-v001.json` — kein `delta` im Namen, nie überschrieben, bei identischem Inhalt wiederverwendet. In der Oberfläche genügt es, nur den Basis-Export zu wählen: der Knopf heißt dann „Export kürzen“, und der Bestätigungsdialog trägt die Warnung. Hinweis: `--profile full` kürzt nicht (Exit 2), und die Vergleichs-Optionen (`--text`, `--no-baseline-update`, `--first-run`, `--allow-shrink`, `--force-session`, `--force-baseline`) gelten hier nicht.

## Profile

| Profil | Inhalt |
|---|---|
| `audit` (Standard) | fachlich relevante Nachrichten, Tool-Aufrufe, Tool-Ergebnisse, IDs, Zustandsflags; Felder entfallen nur bei belegter Redundanz |
| `full` | vollständige Nachrichtenobjekte |
| `compact` | nur sichtbare Nutzer-/Assistant-Nachrichten mit Text |

Exakte Feldregeln: [`_shared/SPEC.md`](_shared/SPEC.md) §6. Gemessene Größen auf echten Exportpaaren: [reports/profile-sizing.md](reports/profile-sizing.md).

## Was liegt danach wo

Alle Ergebnisse entstehen **neben der Basisdatei**, nie im Programmordner. Jede Entscheidung hängt nur vom **Inhalt** der gelesenen Exporte ab; Pfade und Dateinamen der Eingaben stehen nicht im Delta.

| Datei neben der Basis | Bedeutung |
|---|---|
| `<name>.delta-v001.json`, `-v002`, … | das Delta (nur der Zuwachs), fortlaufend nummeriert, nie überschrieben |
| `<name>.baseline-v001.json`, … | versionierte Sicherung der ersetzten Basis |
| `<name>.delta-journal.json` | Journal der Transaktion (für `--recover`) |
| `<name>.delta-lock` | Sperre gegen Parallelbetrieb (bleibt nach dem Lauf liegen) |

Zusätzlich auf Wunsch: `--text [PFAD]` schreibt lesbares Markdown mit neuem und geändertem Text neben das Delta; `--out PFAD` legt die Zieldatei fest (darf nicht existieren).

## Wenn es klemmt

| Meldung (Exit-Code) | Was es bedeutet — was zu tun ist |
|---|---|
| Eingabe-/Schemafehler (`2`) | Pfade und Exporte prüfen (beide müssen lesbare Hermes-Exporte sein). Beim Kürzen: nur `audit`/`compact` kürzen; Vergleichs-Flags sind dort ungültig. |
| Unsicher — Basis **nicht** ersetzt (`3`) | Das Delta liegt vor, aber die Basis wurde bewusst nicht angerührt (z. B. mehrdeutige IDs nach Sitzungsverdichtung). Nichts ist verloren: Ursache prüfen, dann erneut laufen lassen. `--force-baseline` überstimmt die Sperre — nur verwenden, wenn Sie die Ursache verstanden haben. |
| Verifikation fehlgeschlagen (`4`) | Es wurde nichts ersetzt. Lauf wiederholen; bleibt der Fehler, Exportdateien auf Beschädigung prüfen. |
| Dateizugriff (`5`) | Rechte, gesperrte Dateien (Fremdprogramm, OneDrive-Platzhalter, Netzlaufwerk) oder volle Platte prüfen. |
| Andere Instanz arbeitet an derselben Basis (`6`) | Zweite Instanz schließen bzw. warten. Nach einem Absturz: `SessionDelta BASIS NEU --recover` prüft das verwaiste Journal und stellt die Basis bei Bedarf wieder her. |

Jede Entscheidung lässt sich vorher risikolos ansehen: mit `--no-baseline-update` wird das Delta geschrieben, die Basis aber garantiert nicht angerührt.

## Optionen

| Option | Wirkung |
|---|---|
| `--profile audit\|full\|compact` | Ausgabeprofil (Standard `audit`); beim Kürzen nur `audit` oder `compact` |
| `--out PFAD` | Zieldatei für Delta bzw. gekürzten Export (darf nicht existieren) |
| `--text [PFAD]` | zusätzlich Markdown mit neuem und geändertem Text |
| `--no-baseline-update` | Delta schreiben, Basis unverändert lassen |
| `--first-run` | Basis darf fehlen, alles gilt als neu |
| `--allow-shrink` | Vergleich zulassen, wenn der neue Export kürzer ist |
| `--force-session` | verschiedene `session_id` zulassen |
| `--force-baseline` | Sicherheitssperre bei mehrdeutigen IDs überstimmen (nur mit verstandener Ursache) |
| `--recover [PFAD]` | verwaistes Journal prüfen, Basis bei Bedarf wiederherstellen |
| `--describe-profiles` | Feldregeln der Profile ausgeben |
| `--json` | maschinenlesbare Ausgabe |
| `--quiet` | nur Fehler auf stderr |

## Selbst bauen

```powershell
.\_tools\build.ps1              # 130 Tests + beide Exes in dist\
.\_tools\build.ps1 -SkipTests   # nur bauen
```

Voraussetzungen: Windows, `py -3.13`, `pyinstaller`, `tkinter` (in Python enthalten). Die Anwendung selbst braucht zur Laufzeit keine Fremdpakete.

## Für Entwickler und Agenten

```powershell
py -3.13 -m unittest discover -s tests -v
py -3.13 -I _tools\links.py
py -3.13 _tools\measure.py "C:\pfad\zu\exports" --md reports\profile-sizing.md
```

Einen Standard-Datenordner gibt es nicht: `measure.py` verlangt den Exportordner als Pflichtargument. Die echten Exportpaare prüft die Suite nur, wenn der Ordner ausdrücklich genannt wird (`$env:SESSIONDELTA_REAL_DIR = "C:\pfad\zu\exports"`); ohne ihn werden diese Tests übersprungen. Letzte Prüfergebnisse: [reports/TESTBERICHT.md](reports/TESTBERICHT.md). Die GitHub-Actions aus [`.github/workflows/ci.yml`](.github/workflows/ci.yml) laufen Tests und Link-Prüfung unter Windows mit Python 3.13.

Verbindlich ist [`_shared/SPEC.md`](_shared/SPEC.md): Exportschema (§1), Schlüsselwahl und Identität (§2), Inhaltsbegriff (§3), Klassifikation (§4), Delta-Schema (§5), Profile (§6), Einzel-Export kürzen (§7), Pfade und Namen (§8), Transaktion (§9), wann die Basis ersetzt wird (§10), Grenzen (§11) — inklusive Garantien (Kollisionsprüfung, kein Überschreiben, Idempotenz, Verifikation vor dem Ersetzen, Sicherung, Journal und Wiederherstellung, Sperre, pfadunabhängige Deltas).

Das Repository ist ein ICM-Arbeitsordner (Ordnerstruktur als Agenten-Architektur):

```text
AGENTS.md                  Einstieg für Agenten: wo was liegt, wohin bei welcher Aufgabe
CONTEXT.md                 Überblick: Fabrik, Produkt, Ablauf, Status
README.md                  diese Anleitung
LICENSE                    MIT-Lizenz
_shared/                   Fabrik: verbindliche Regeln (SPEC.md)
_tools/                    Werkzeuge: build.ps1, measure.py, links.py, PyInstaller-Einstiege
sessiondelta/              Quellpaket (Vergleich, Profile, Transaktion, Kürzen, CLI, GUI)
tests/                     unittest-Suite (130 Tests)
reports/                   Produkt: Messwerte, Testbericht
docs/                      Anleitungsbilder (GUI-Übersicht)
.github/workflows/         CI: Tests und Link-Prüfung
build/, dist/              erzeugte Artefakte (gitignoriert)
```

Jeder Arbeitsordner hat eine eigene `CONTEXT.md` mit Inputs, Ablauf, Outputs und Check. Details: [AGENTS.md](AGENTS.md), [CONTEXT.md](CONTEXT.md).

## Lizenz

MIT — siehe [LICENSE](LICENSE). © 2026 purplerita98
