# sessiondelta – deterministischer Delta-Kern

One job: den Vergleich zweier Exporte, das Delta-Dokument, die Transaktion und die Bedienoberflächen als Paket `sessiondelta` bereitstellen. Der Paketname ist Vertrag: `tests/`, `_tools/` und die PyInstaller-Einstiege importieren `sessiondelta.*`.

## Inputs
- Working (dieser Lauf): zwei Export-JSONs (Basis, neuer Export) – Pfade kommen vom Aufrufer (CLI, GUI, Tests)
- Reference (jeder Lauf): `../_shared/SPEC.md` (echtes Verhalten: Schema, Schlüsselwahl, Profile, Transaktionsregeln)

Do NOT load: `reports/`, `build/`, `dist/`, echte Exporte außerhalb der Testdaten.

## Module

| Modul | Aufgabe |
|---|---|
| `pipeline.py` | Ablauf und Vertrag: `Options`, `Plan`, `Result`, `analyze`, `apply`, `recover`, `build_delta_doc`, `build_text`, `verify_*`; Konstanten `TOOL`, `VERSION`, `DELTA_SCHEMA` |
| `compare.py` | Schlüsselwahl (`pick_key_mode`), Identitätsprüfung, Klassifikation (`compare`), Werkzeug-Marker, Reihenfolge (`order_check`) |
| `schema.py` | Export-Schema-Prüfung und Feldregeln der Profile `full`/`audit`/`compact` |
| `fsio.py` | striktes Kodieren/Dekodieren, atomares Schreiben, SHA-256, Versionierung (`delta-vNNN`), Kollisionsprüfung, Betriebssystem-Sperre |
| `journal.py` | Journal je Transaktion und Wiederherstellung |
| `errors.py` | Fehlertypen und Exit-Codes |
| `cli.py` | Kommandozeile: `main()`, `_pause()` |
| `gui.py` | tkinter-Oberfläche: `SessionDeltaApp`, `main()` (zweites Feld leer → Einzel-Export kürzen) |
| `shrink.py` | Einzel-Export kürzen ohne Vergleich: `ShrinkPlan`, `shrink_plan`, `shrink_apply`, `shrink_export`, `build_shrunk_export`, `SHRINK_WARNING` |
| `__init__.py` | exportiert `TOOL`, `VERSION` |

## Prozess
1. Regeländerungen zuerst gegen `../_shared/SPEC.md` prüfen; Umsetzung gehört in `schema.py`/`compare.py`/`pipeline.py`, nicht in `cli.py` oder `gui.py`.
2. Version nur in `pipeline.py` (`VERSION`) ändern und mitziehen: `../_tools/version_cli.txt`, `../_tools/version_gui.txt`, `../tests/test_regressions_202.py`.
3. Tests laufen lassen: `py -3.13 -m unittest discover -s tests` (aus dem Repo-Root).

## Outputs
- Delta-Datei, Textauszug, Sicherung, Journal neben der Basisdatei (Namen und Schema: `../_shared/SPEC.md` §5 und §8)
- gekürzter Einzel-Export `<stem>.<profil>-vNNN.json` (`shrink.py`, Regeln: `../_shared/SPEC.md` §7; Quelle bleibt unangetastet)

## Check
`py -3.13 -m unittest discover -s tests` – 0 Fehler; 0–2 datenabhängige Skips (`../tests/CONTEXT.md`).
