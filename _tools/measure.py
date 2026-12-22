"""Misst die tatsaechlichen Dateigroessen der drei Profile auf echten Paaren.

Aufruf:  py -3.13 _tools/measure.py ORDNER [--json PFAD] [--md PFAD]

ORDNER enthaelt Export-JSONs; Paare werden ueber session_id und exported_at
gebildet. Es gibt keinen Standardpfad: die Quelle muss immer genannt werden.
"""

from __future__ import annotations

import argparse
import glob
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sessiondelta.pipeline import Options, analyze


def pairs(source: Path):
    by_session = defaultdict(list)
    artifacts = (".delta-v", ".baseline-v", ".delta-journal", ".delta-lock", ".audit-v", ".compact-v")
    for name in sorted(glob.glob(str(Path(source) / "*.json"))):
        if any(marker in Path(name).name for marker in artifacts):
            continue
        doc = json.loads(Path(name).read_text(encoding="utf-8"))
        by_session[doc.get("session_id")].append((doc.get("exported_at") or "", Path(name)))
    out = []
    for session_id, items in by_session.items():
        items.sort()
        for first, second in zip(items, items[1:]):
            out.append((session_id, first, second))
    return sorted(out, key=lambda x: (x[1][0], x[2][0]))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Profilgroessen auf echten Exportpaaren messen.")
    parser.add_argument("quelle", help="Ordner mit Export-JSONs (Pflicht; Paare je session_id und exported_at)")
    parser.add_argument("--json")
    parser.add_argument("--md")
    args = parser.parse_args(argv)
    source = Path(args.quelle)
    if not source.is_dir():
        parser.error(f"Quellordner nicht gefunden: {source}")

    rows = []
    for index, (session_id, first, second) in enumerate(pairs(source)):
        plan = analyze(first[1], second[1], Options(profile="audit"))
        if plan.nothing_to_do:
            continue
        full_source = second[1].stat().st_size
        rows.append({
            "paar": f"{len(plan.old_msgs)} -> {len(plan.new_msgs)}",
            "sitzung": (second[1].name[:44]),
            "neu_gesamt_bytes": full_source,
            "delta_full": plan.sizes["full"],
            "delta_audit": plan.sizes["audit"],
            "delta_compact": plan.sizes["compact"],
            "counts": plan.counts,
        })

    totals = {key: sum(row[key] for row in rows)
              for key in ("neu_gesamt_bytes", "delta_full", "delta_audit", "delta_compact")}

    def pct(value: int) -> str:
        return f"{100 * value / totals['delta_full']:.1f} %"

    lines = [
        "# Profilgroessen auf echten Exportpaaren",
        "",
        f"Grundlage: {len(rows)} zeitlich aufeinanderfolgende Exportpaare aus `{source}`.",
        "Gemessen wird die erzeugte Delta-Datei (JSON, UTF-8, eingerueckt).",
        "",
        "| Paar (Nachrichten) | neuer Export | Full | Audit | Compact |",
        "|---|---|---|---|---|",
    ]
    for row in rows:
        lines.append(
            f"| {row['paar']} | {row['neu_gesamt_bytes']:,} B | {row['delta_full']:,} B | "
            f"{row['delta_audit']:,} B | {row['delta_compact']:,} B |"
        )
    lines += [
        f"| **Summe** | **{totals['neu_gesamt_bytes']:,} B** | **{totals['delta_full']:,} B** | "
        f"**{totals['delta_audit']:,} B** | **{totals['delta_compact']:,} B** |",
        "",
        "## Reduktion gegenueber dem Delta im Full-Profil",
        "",
        f"- Audit:   {totals['delta_audit']:,} B = {pct(totals['delta_audit'])} von Full "
        f"({100 * (1 - totals['delta_audit'] / totals['delta_full']):.1f} % kleiner)",
        f"- Compact: {totals['delta_compact']:,} B = {pct(totals['delta_compact'])} von Full "
        f"({100 * (1 - totals['delta_compact'] / totals['delta_full']):.1f} % kleiner)",
        "",
        "## Reduktion gegenueber dem vollstaendigen neuen Export",
        "",
        f"- Der neue Export umfasst zusammen {totals['neu_gesamt_bytes']:,} B.",
        f"- Das Audit-Delta ist {100 * totals['delta_audit'] / totals['neu_gesamt_bytes']:.1f} % davon.",
        f"- Das Compact-Delta ist {100 * totals['delta_compact'] / totals['neu_gesamt_bytes']:.1f} % davon.",
        "",
    ]
    report = "\n".join(lines)
    print(report)

    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(json.dumps({"rows": rows, "totals": totals}, ensure_ascii=False, indent=2),
                                   encoding="utf-8")
    if args.md:
        Path(args.md).parent.mkdir(parents=True, exist_ok=True)
        Path(args.md).write_text(report, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
