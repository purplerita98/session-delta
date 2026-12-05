# Profilgroessen auf echten Exportpaaren

Grundlage: 11 zeitlich aufeinanderfolgende Exportpaare aus `D:\Open-Webui\session reports`.
Gemessen wird die erzeugte Delta-Datei (JSON, UTF-8, eingerueckt).

| Paar (Nachrichten) | neuer Export | Full | Audit | Compact |
|---|---|---|---|---|
| 8 -> 14 | 115,744 B | 67,907 B | 58,966 B | 7,193 B |
| 14 -> 73 | 397,331 B | 331,687 B | 244,344 B | 67,213 B |
| 4 -> 8 | 23,626 B | 12,168 B | 8,914 B | 4,472 B |
| 167 -> 218 | 629,094 B | 234,827 B | 173,659 B | 48,208 B |
| 6 -> 167 | 763,862 B | 755,922 B | 612,440 B | 92,128 B |
| 2 -> 20 | 104,192 B | 92,751 B | 78,257 B | 5,468 B |
| 27 -> 35 | 192,516 B | 158,963 B | 116,294 B | 7,645 B |
| 123 -> 244 | 778,146 B | 455,180 B | 386,593 B | 12,613 B |
| 14 -> 401 | 1,606,423 B | 1,432,571 B | 1,216,953 B | 71,513 B |
| 90 -> 296 | 1,463,753 B | 1,120,337 B | 610,010 B | 51,323 B |
| 310 -> 483 | 2,823,991 B | 1,184,508 B | 672,627 B | 12,948 B |
| **Summe** | **8,898,678 B** | **5,846,821 B** | **4,179,057 B** | **380,724 B** |

## Reduktion gegenueber dem Delta im Full-Profil

- Audit:   4,179,057 B = 71.5 % von Full (28.5 % kleiner)
- Compact: 380,724 B = 6.5 % von Full (93.5 % kleiner)

## Reduktion gegenueber dem vollstaendigen neuen Export

- Der neue Export umfasst zusammen 8,898,678 B.
- Das Audit-Delta ist 47.0 % davon.
- Das Compact-Delta ist 4.3 % davon.
