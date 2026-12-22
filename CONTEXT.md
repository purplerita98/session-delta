# session-delta – Factory, Produkt und Ablauf

SessionDelta 2.1.0 ist ein deterministisches Werkzeug (Python 3.13, Standardbibliothek + tkinter; PyInstaller nur für den Build). Ein Lauf liest zwei Hermes-Sitzungsexporte, schreibt nur den Zuwachs als Delta (`sessiondelta/delta-v2`) neben die Basis und ersetzt die Basis nur unter den Bedingungen aus `_shared/SPEC.md` §10. Verbindliche Regeln: [_shared/SPEC.md](_shared/SPEC.md). Öffentliche Anleitung: [README.md](README.md).

## Fabrik und Produkt

| Rolle | Ordner | Inhalt |
|---|---|---|
| Fabrik (stabil über Läufe) | `sessiondelta/`, `tests/`, `_shared/`, `_tools/` | Quellpaket, Prüfsuite, Regeln, Build- und Messwerkzeuge |
| Produkt (je Lauf neu) | `dist/`, `build/`, `reports/` | die beiden EXEs, PyInstaller-Zwischenstand, Messwerte und Testbericht |

Die Fabrik ist die Quelle; `dist/` und `reports/profile-sizing.*` werden erzeugt und nicht von Hand gepflegt.

## Ablauf

1. Ändern: Code in `sessiondelta/` und/oder Regel in `_shared/SPEC.md`.
2. Prüfen: `py -3.13 -m unittest discover -s tests` (Vertrag: [tests/CONTEXT.md](tests/CONTEXT.md)).
3. Bauen: `_tools\build.ps1` – führt die Tests erneut aus und erzeugt `dist/SessionDelta.exe` und `dist/SessionDelta-GUI.exe`.
4. Messen (nur bei Bedarf): [_tools/CONTEXT.md](_tools/CONTEXT.md) → `_tools/measure.py`, Ergebnisse nach `reports/`.
5. Einzelnen Export kürzen (ohne Vergleich, kein Delta): `SessionDelta export.json --profile compact|audit` → `<name>.<profil>-vNNN.json`, Original bleibt unverändert (Regeln: [_shared/SPEC.md](_shared/SPEC.md) §7).

## Laufzeitdaten

Die eigentlichen Exporte, Deltas, Sicherungen, Journale und Sperrdateien liegen neben der jeweiligen Basisdatei außerhalb des Repos (Namen und Regeln: [_shared/SPEC.md](_shared/SPEC.md) §8). Einen Standard-Datenordner gibt es nicht: `_tools/measure.py` bekommt den Exportordner als Pflichtargument, die echten Testpaare ihren Ordner ausdrücklich über `SESSIONDELTA_REAL_DIR` (ohne ihn werden sie übersprungen).

## Status

Status ist, was auf der Platte liegt: `dist/` (falls gebaut; gitignoriert), `reports/profile-sizing.md` (Messung), `reports/TESTBERICHT.md` (letzter Prüfbericht, Stand 2026-11-26, Version 2.0.2). Einen Index, der gepflegt werden müsste, gibt es nicht.
