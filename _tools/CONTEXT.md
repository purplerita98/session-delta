# _tools – Build-, Mess- und Prüfwerkzeuge

One job: alles, was der Arbeitsordner selbst aufruft – nicht der Werkzeugcode selbst.

## Inhalt

| Datei | Rolle | Aufruf (aus dem Repo-Root) |
|---|---|---|
| `build.ps1` | Check + Build: Tests, dann PyInstaller für beide EXEs | `_tools\build.ps1` (optional `-SkipTests`) |
| `measure.py` | Profilgrößen auf echten Exportpaaren messen, Markdown/JSON schreiben | `py -3.13 _tools/measure.py ORDNER --md reports/profile-sizing.md --json reports/profile-sizing.json` (ORDNER = Exportordner, Pflicht) |
| `cli_entry.py` | PyInstaller-Einstieg CLI (`sessiondelta.cli`) | nur durch `build.ps1` |
| `gui_entry.py` | PyInstaller-Einstieg GUI (`sessiondelta.gui`) | nur durch `build.ps1` |
| `version_cli.txt`, `version_gui.txt` | Windows-Versionsressourcen (2.1.0) für die PyInstaller-Läufe | von `build.ps1` gelesen |
| `links.py` | prüft relative Links und Input-Pfade aller `.md` | `py -3.13 -I _tools/links.py` |

## Inputs
- Working (dieser Lauf): `../sessiondelta/` (Quellpaket), `../tests/` (Suite)
- Reference (jeder Lauf): `../_shared/SPEC.md` (Version und Regeln, die die Werkzeuge umsetzen)

Do NOT load: `build/`, `dist/`, einzelne Exporte; `measure.py` liest ausschließlich den als Pflichtargument übergebenen Ordner (kein Standardpfad, keine Env-Variable).

## Prozess
1. Skripte aus dem Repo-Root aufrufen; sie lokalisieren die Wurzel selbst (`Split-Path -Parent $PSScriptRoot` bzw. `parents[1]`).
2. `build.ps1` löscht `build/` und `dist/` vor jedem Lauf und baut beide EXEs neu (`--paths .`, `--specpath build`).
3. Version nur zusammen mit `../sessiondelta/pipeline.py` (`VERSION`) ändern.

## Outputs
- `../build/`, `../dist/` (PyInstaller), `../reports/profile-sizing.md` (nur wenn `measure.py` mit `--md` läuft); `--json` schreibt eine lokale, gitignorierte Fassung

## Check
`py -3.13 -I _tools/links.py` meldet `0 broken`; `_tools\build.ps1` endet mit „Fertig“ und beide EXEs in `../dist/` starten (`dist\SessionDelta.exe --version` gibt `SessionDelta 2.1.0`).
