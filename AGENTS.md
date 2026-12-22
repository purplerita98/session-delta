# session-delta (SessionDelta 2.1.0)

Werkzeug für Hermes-Sitzungsexporte: vergleicht Basis-Export und neuen Export (JSON) und schreibt **nur den Zuwachs** in eine versionierte Delta-Datei; die Basis wird danach atomar ersetzt. Ein einzelner Export lässt sich ohne Vergleich nach `audit` oder `compact` kürzen (kein Delta, Original bleibt unangetastet). Alles deterministisch, ohne LLM. Mit `_tools\build.ps1` entstehen `dist/SessionDelta.exe` (CLI) und `dist/SessionDelta-GUI.exe` (GUI); im Repo liegen keine EXEs. Die Artefakte in `reports/` gehören dazu.

## Wo was liegt

| Ordner | Inhalt | Vertrag |
|---|---|---|
| `sessiondelta/` | Quellpaket: Vergleich, Schema/Profile, Schreiben/Journal/Sperre, Kürzen eines Einzel-Exports, CLI, GUI | [sessiondelta/CONTEXT.md](sessiondelta/CONTEXT.md) |
| `tests/` | unittest-Suite (130 Tests) | [tests/CONTEXT.md](tests/CONTEXT.md) |
| `_shared/` | Factory: verbindliche Feld-, Vergleichs- und Transaktionsregeln | [_shared/CONTEXT.md](_shared/CONTEXT.md) |
| `_tools/` | Build (`build.ps1`), Messung (`measure.py`), PyInstaller-Einstiege, `links.py` | [_tools/CONTEXT.md](_tools/CONTEXT.md) |
| `reports/` | Produkt: gemessene Profilgrößen, historischer Testbericht | [reports/CONTEXT.md](reports/CONTEXT.md) |
| `.github/` | CI (GitHub Actions): Tests und Link-Prüfung unter Windows/Python 3.13 | — |
| `build/`, `dist/` | erzeugte Artefakte (gitignoriert) | — |
| `README.md` | öffentliche Anleitung: Überblick, Schnellstart, Optionen, Ordnerstruktur | — |

Überblick über Fabrik, Produkt und Ablauf: [CONTEXT.md](CONTEXT.md).

## Route nach Aufgabe

| Wenn | Gehe zu | Dann stopp bei |
|---|---|---|
| Verhalten (Vergleich, Profile, Transaktion) ändern | [_shared/SPEC.md](_shared/SPEC.md), dann [sessiondelta/CONTEXT.md](sessiondelta/CONTEXT.md) | Testlauf (Check aus `tests/CONTEXT.md`) |
| Tests laufen lassen | `py -3.13 -m unittest discover -s tests` | Testausgabe: 0 Fehler, Skips erlaubt |
| Exes bauen | `_tools\build.ps1` (führt Tests aus und baut beide EXEs) | `dist/` |
| Einzelnen Export kürzen (ohne Vergleich) | [sessiondelta/CONTEXT.md](sessiondelta/CONTEXT.md) (`shrink.py`), Regeln in [_shared/SPEC.md](_shared/SPEC.md) §7 | neuer Export `<name>.<profil>-vNNN.json`, Quelle unverändert |
| Profilgrößen messen | [reports/CONTEXT.md](reports/CONTEXT.md) | Messwerte in `reports/` |
| Links und Input-Pfade prüfen | `py -3.13 -I _tools/links.py` | 0 gebrochen |
| Bedienung durch Menschen | [README.md](README.md) | — |

## Die eine Regel

Erst Testlauf ohne Fehler, dann Build. Regeln stehen in `_shared/SPEC.md`; `sessiondelta/` setzt sie um, statt sie in Kommentaren zu kopieren. Laufzeitdaten (Exporte, Deltas, Sicherungen, Journal, Sperre) liegen im Ordner der jeweiligen Basisdatei, nie im Repo.
