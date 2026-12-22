# reports – Produkt: Messwerte und Prüfbericht

One job: die Ergebnisse der letzten Mess- und Prüfläufe aufbewahren. Was ein Werkzeug erzeugt, wird hier nicht von Hand gepflegt.

## Inhalt

| Datei | Herkunft | Stand | Pflege |
|---|---|---|---|
| `profile-sizing.md` | `py -3.13 _tools/measure.py ORDNER --md reports/profile-sizing.md` | 2026-11-26, 11 Paare (Lauf auf lokalem Exportordner) | generiert, neu erzeugen statt editieren; im Repo liegt nur die Tabelle, keine Sitzungsnamen |
| `TESTBERICHT.md` | Prüfrunde zur Version 2.0.2 | 2026-11-26 | historischer Bericht; Pfadangaben darin stammen aus der Ablage vor dem ICM-Umbau (`SPEC.md` → `_shared/SPEC.md`, `measure.py` → `_tools/measure.py`) |

## Inputs
- Working (dieser Lauf): Exportordner mit echten Exportpaaren – Pflichtargument von `measure.py`, kein Standardpfad (Lauf vom 2026-11-26 auf lokalem Exportordner)
- Reference (jeder Lauf): `../_tools/measure.py` (erzeugt die Messwerte), `../_shared/SPEC.md` (Profile, die gemessen werden)

## Prozess
1. Messung erneuern: `py -3.13 _tools/measure.py "C:\pfad\zu\exports" --md reports/profile-sizing.md` (aus dem Repo-Root; erster Parameter ist der Exportordner). `--json reports/profile-sizing.json` ist optional, erzeugt eine lokale Fassung mit Sitzungs-Slugs und ist gitignoriert.
2. Historie nicht überschreiben: alte Stände bleiben liegen; eine neue Prüfrunde bekommt ein neues Datum im Bericht oder eine neue Datei.

## Outputs
- `profile-sizing.md` (generiert), `TESTBERICHT.md` (Bericht); `profile-sizing.json` nur lokal (gitignoriert)

## Check
Die Summenzeilen in `profile-sizing.md` stimmen mit den Einzelzeilen überein (Mittel aus einem Lauf); ein Bericht nennt Datum, Version und die ausgeführten Befehle.
