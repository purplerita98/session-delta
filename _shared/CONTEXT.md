# _shared – Factory: verbindliche Regeln

One job: die stabilen Regeln des Werkzeugs an einem Ort halten, getrennt von Code und Produkt.

## Inhalt
- `SPEC.md` – Spezifikation 2.1.0: erwartetes Exportschema, Schlüsselwahl und Identitätsprüfung, Inhaltsbegriff, Klassifikation, Delta-Schema (`sessiondelta/delta-v2`), Feldregeln der Profile, Pfad- und Namensregeln, Transaktionszustände, Bedingung für die Basisersetzung.

## Inputs
- Reference (jeder Lauf): `../sessiondelta/` (setzt die Regeln um)

## Prozess
1. Regeländerung zuerst hier beschreiben (Abschnitt und Bedingung), dann in `../sessiondelta/` umsetzen.
2. Abweichung zwischen Code und Spec ist ein Fehler: entweder Code oder Spec nachziehen, nie beides widersprechend lassen.

## Outputs
- `SPEC.md` (von Hand gepflegt, nicht generiert)

## Check
Ein Testlauf (`../tests/CONTEXT.md`) deckt die geänderte Regel ab; eine Regel ohne zugehörigen Test gilt als offen und gehört in `../reports/TESTBERICHT.md` unter offene Grenzen.
