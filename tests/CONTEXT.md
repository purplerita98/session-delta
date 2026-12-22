# tests – Prüfsuite (unittest, 130 Tests)

One job: das Verhalten des Pakets `sessiondelta` gegen Spezifikation und echte Exporte prüfen.

## Inputs
- Working (dieser Lauf): Fixtures aus `helpers.py` (im Temp-Ordner erzeugt), temporäre Kopien der echten Paare
- Reference (jeder Lauf): `../_shared/SPEC.md`
- Reference (jeder Lauf): `../sessiondelta/` (Prüfgegenstand)
- Reference (jeder Lauf): `../tests/helpers.py` (Pfad- und Export-Bauhilfen)

Do NOT load: `reports/`, `build/`, `dist/`. Echte Exporte haben keinen Standardordner: `helpers.REAL_DIR` ist nur gesetzt, wenn `SESSIONDELTA_REAL_DIR` ausdrücklich auf einen Ordner zeigt; sonst wird `test_real_pairs.py` übersprungen.

## Aufbau

| Datei | Tests | Gegenstand |
|---|---|---|
| `test_core.py` | 32 | Kodierung, atomares Schreiben, Versionierung, Kollisionen, Schema, Profile, Vergleich |
| `test_pipeline.py` | 33 | Ablauf, Idempotenz, Sperren, Schreib-/Verifikationsfehler, Recovery, Textausgabe, CLI, Pfadunabhängigkeit des Deltas |
| `test_regressions.py` | 17 | die neun Fehler der ersten Prüfrunde |
| `test_regressions_202.py` | 15 | Platzhalter, Identität, Metadaten, Redundanz, Version |
| `test_real_pairs.py` | 5 | echte Exportpaare, Kette, Verdichtung (übersprungen ohne `SESSIONDELTA_REAL_DIR`) |
| `test_gui.py` | 12 | tkinter-Oberfläche ohne Maus (übersprungen ohne Display/tkinter); Einzel-Export kürzen mit Warnung |
| `test_tools.py` | 4 | `_tools/measure.py` (Quellordner als Pflichtargument), `helpers.REAL_DIR` nur aus `SESSIONDELTA_REAL_DIR` |
| `test_shrink.py` | 12 | Einzel-Export kürzen (`full > audit > compact`): Original unangetastet, Namen `audit`/`compact` statt `delta`, Warnung, Wiederverwendung, CLI |

## Prozess
1. Aus dem Repo-Root starten: `py -3.13 -m unittest discover -s tests` (nicht `pytest`; `tests/helpers.py` wird als Top-Level-Modul `helpers` importiert, das trägt nur `-s tests`).
2. Echte Paare ausdrücklich einschalten: `SESSIONDELTA_REAL_DIR=<Exportordner> py -3.13 -m unittest discover -s tests`; ohne Angabe bleibt nur `test_real_pairs.py` außen vor.
3. Fehlschlag zuerst reproduzieren, dann in `../sessiondelta/` beheben; einen Test nie an kaputten Code anpassen.

## Outputs
- Testausgabe auf stdout; keine Dateien im Repo (Temporäres unter `%TEMP%`, von den Tests aufgeräumt)

## Check
0 Fehler. Übersprungen sind: ohne `SESSIONDELTA_REAL_DIR` die 5 Tests aus `test_real_pairs.py`; mit Ordner bis zu 2 davon (Kette mit drei Exporten, Verdichtungspaar „aufbau“), solange der Datenbestand sie nicht enthält. `test_real_pairs.py` prüft den Zuwachs schlüsselmodus-korrekt (SPEC §2: `id`, `message_uid`, sonst Inhalts-Hash), fordert bei `message_uid`-Modus die übertragenen `id`-Änderungen mit alt/neu ein und führt Exporte mit identischem `exported_at` (dieselbe Datei unter zwei Namen) nur einmal. Ein Fehlschlag hier ist ein Verstoß gegen `../_shared/SPEC.md`, kein Datenproblem.
