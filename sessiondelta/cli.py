"""Kommandozeile - fuer automatisierte Ablaeufe und Skripte."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import fsio
from .errors import SessionDeltaError
from .pipeline import TOOL, VERSION, Options, analyze, apply
from .schema import DEFAULT_PROFILE, PROFILES, describe_profiles
from .shrink import SHRINK_PROFILES, SHRINK_WARNING, shrink_export

# Optionen, die nur fuer den Vergleich zweier Exporte gelten.
_COMPARE_ONLY = (
    ("--text", "text"),
    ("--no-baseline-update", "no_baseline_update"),
    ("--first-run", "first_run"),
    ("--allow-shrink", "allow_shrink"),
    ("--force-session", "force_session"),
    ("--force-baseline", "force_baseline"),
)


def _human(result) -> str:
    plan = result.plan
    counts = result.counts
    lines = [f"{TOOL} {VERSION} - Profil {plan.profile}"]
    lines.append(f"  Basis        : {plan.baseline_path}  ({len(plan.old_msgs)} Nachrichten)")
    lines.append(f"  Neuer Export : {plan.new_path}  ({len(plan.new_msgs)} Nachrichten)")
    lines.append(f"  Schluessel   : {plan.comparison.key_mode}")
    if result.nothing_to_do:
        lines.append("  Ergebnis     : keine Aenderung - Basis und Export sind identisch, nichts geschrieben.")
        return "\n".join(lines)
    lines.append(
        f"  Zuwachs      : {counts['added']} neu, {counts['changed']} geaendert, "
        f"{counts['removed']} entfernt, {counts['metadata_changed']} nur Zustand"
    )
    lines.append(f"  Uebertragen  : {counts['included']} Nachrichten im Delta (Profil {plan.profile})")
    if plan.delta_path:
        size = plan.delta_path.stat().st_size if plan.delta_path.exists() else 0
        suffix = " (bereits vorhanden, wiederverwendet)" if result.reused_delta else ""
        lines.append(f"  Delta        : {plan.delta_path}  ({size} Bytes){suffix}")
        others = ", ".join(f"{k}={v}" for k, v in plan.sizes.items() if k != plan.profile)
        lines.append(f"  Groessen     : {plan.profile}={plan.sizes.get(plan.profile, 0)} B | {others}")
    if result.text_path:
        lines.append(f"  Textausgabe  : {result.text_path}")
    if result.baseline_updated:
        lines.append(f"  Basis ersetzt: ja, Sicherung {result.backup_path}")
    elif result.blocked_reason:
        lines.append(f"  Basis        : NICHT ersetzt - {result.blocked_reason}")
    else:
        lines.append("  Basis        : unveraendert (auf Wunsch)")
    lines.append(f"  Verifiziert  : {', '.join(result.verified) or '-'}")
    for warning in plan.warnings:
        lines.append(f"  HINWEIS      : {warning}")
    return "\n".join(lines)


def _human_shrink(result) -> str:
    plan = result.plan
    lines = [f"{TOOL} {VERSION} - Einzel-Export gekuerzt (Profil {plan.profile})"]
    lines.append(f"  Quelle       : {plan.source_path}  ({plan.messages_before} Nachrichten, {plan.source_size} B)")
    suffix = " (bereits vorhanden, wiederverwendet)" if result.reused else ""
    lines.append(f"  Export       : {result.out_path}  ({plan.messages_after} Nachrichten, "
                 f"{len(plan.out_bytes)} B){suffix}")
    lines.append(f"  Entfernt     : {plan.dropped_messages} Nachrichten")
    lines.append(f"  Verifiziert  : {', '.join(result.verified) or '-'}")
    for warning in result.warnings:
        lines.append(f"  HINWEIS      : {warning}")
    return "\n".join(lines)


def _json_shrink_out(result) -> str:
    plan = result.plan
    payload = {
        "tool": TOOL,
        "version": VERSION,
        "mode": "shrink",
        "profile": plan.profile,
        "source": str(plan.source_path),
        "source_sha256": plan.source_sha,
        "out": str(result.out_path),
        "reused": result.reused,
        "messages_before": plan.messages_before,
        "messages_after": plan.messages_after,
        "dropped_messages": plan.dropped_messages,
        "sizes": {"source": plan.source_size, "out": len(plan.out_bytes)},
        "warning": plan.warnings[0] if plan.warnings else None,
        "warnings": plan.warnings,
        "verified": result.verified,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _run_shrink(args, parser) -> int:
    """Genau ein Export angegeben: diesen kuerzen (audit/compact), kein Delta."""
    if args.profile not in SHRINK_PROFILES:
        print(f"FEHLER: Profil '{args.profile}' kuerzt nicht. Zum Kuerzen erlaubt: "
              f"{', '.join(SHRINK_PROFILES)}.", file=sys.stderr)
        return 2
    conflicting = [flag for flag, attr in _COMPARE_ONLY if getattr(args, attr)]
    if conflicting:
        print(f"FEHLER: {', '.join(conflicting)} gilt nur fuer den Vergleich zweier Exporte "
              "(nicht fuer das Kuerzen eines einzelnen Exports).", file=sys.stderr)
        return 2
    try:
        result = shrink_export(Path(args.alt).expanduser(), args.profile,
                               out=Path(args.out).expanduser() if args.out else None)
    except SessionDeltaError as exc:
        print(f"\nFEHLER: {exc}", file=sys.stderr)
        return exc.exit_code
    except OSError as exc:
        print(f"\nFEHLER beim Dateizugriff: {exc}", file=sys.stderr)
        return 5
    print(f"WARNUNG: {SHRINK_WARNING}", file=sys.stderr)
    if args.json:
        print(_json_shrink_out(result))
    elif not args.quiet:
        print(_human_shrink(result))
    return 0


def _json_out(result) -> str:
    plan = result.plan
    payload = {
        "tool": TOOL,
        "version": VERSION,
        "profile": plan.profile,
        "nothing_to_do": result.nothing_to_do,
        "counts": result.counts,
        "delta": str(result.delta_path) if result.delta_path else None,
        "reused_delta": result.reused_delta,
        "text": str(result.text_path) if result.text_path else None,
        "baseline_updated": result.baseline_updated,
        "backup": str(result.backup_path) if result.backup_path else None,
        "blocked_reason": result.blocked_reason,
        "warnings": plan.warnings,
        "verified": result.verified,
        "sizes": plan.sizes,
        "key_mode": plan.comparison.key_mode,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def ask(question: str, default: str | None = None) -> str:
    suffix = f" [{default}]" if default else ""
    while True:
        try:
            answer = input(f"{question}{suffix}: ").strip().strip('"').strip("'")
        except EOFError:
            raise SystemExit(2) from None
        if answer:
            return answer
        if default:
            return default


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="SessionDelta",
        description="Vergleicht zwei Sitzungsexporte und schreibt nur den Zuwachs heraus. "
                    "Mit nur einem Export wird dieser gekuerzt (Profil audit oder compact, kein Delta).",
    )
    parser.add_argument("alt", nargs="?",
                        help="Basis-Export (aeltere Datei); allein angegeben: der zu kuerzende Export")
    parser.add_argument("neu", nargs="?",
                        help="neuer Export (enthaelt die Basis); fehlt er, wird der erste gekuerzt")
    parser.add_argument("--profile", choices=PROFILES, default=DEFAULT_PROFILE,
                        help=f"Ausgabeprofil (Standard: {DEFAULT_PROFILE}); beim Kuerzen audit oder compact")
    parser.add_argument("--out", help="Zieldatei fuer das Delta bzw. den gekuerzten Export (darf nicht existieren)")
    parser.add_argument("--text", nargs="?", const="__auto__", default=None,
                        help="zusaetzlich lesbares Markdown (ohne Wert: neben dem Delta)")
    parser.add_argument("--no-baseline-update", action="store_true",
                        help="Basis unveraendert lassen")
    parser.add_argument("--first-run", action="store_true",
                        help="Basis darf fehlen; alles im Export gilt als neu")
    parser.add_argument("--allow-shrink", action="store_true",
                        help="auch vergleichen, wenn der neue Export kuerzer ist")
    parser.add_argument("--force-session", action="store_true",
                        help="verschiedene session_id zulassen")
    parser.add_argument("--force-baseline", action="store_true",
                        help="Sicherheitssperre bei mehrdeutigen IDs ueberstimmen")
    parser.add_argument("--recover", nargs="?", const="__auto__", default=None,
                        help="verwaistes Journal pruefen und Basis bei Bedarf wiederherstellen")
    parser.add_argument("--describe-profiles", action="store_true",
                        help="Feldregeln der Profile ausgeben")
    parser.add_argument("--json", action="store_true", help="maschinenlesbare Ausgabe")
    parser.add_argument("--quiet", action="store_true", help="nur Fehler")
    parser.add_argument("--no-pause", action="store_true", help="Konsole nicht anhalten")
    parser.add_argument("--version", action="version", version=f"{TOOL} {VERSION}")
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = [a.strip().strip('"').strip("'") for a in (sys.argv[1:] if argv is None else argv)]
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.describe_profiles:
        print(describe_profiles())
        return 0

    if args.recover is not None:
        from .journal import journal_path_for, recover

        if args.recover == "__auto__":
            if not args.alt:
                print("FEHLER: --recover braucht einen Pfad oder eine Basisdatei.", file=sys.stderr)
                return 2
            target = journal_path_for(Path(args.alt))
        else:
            target = Path(args.recover)
        try:
            report = recover(target)
        except SessionDeltaError as exc:
            print(f"FEHLER: {exc}", file=sys.stderr)
            return exc.exit_code
        print(f"Journal {report.journal}")
        print(f"  Status     : {report.status}")
        print(f"  Basis      : {report.baseline}")
        print(f"  Aktuell    : {(report.current_sha or 'fehlt')[:12]}")
        print(f"  Vorher     : {(report.expected_before or 'unbekannt')[:12]}")
        print(f"  Ergebnis   : {report.message}")
        return 0

    if args.alt and not args.neu:
        return _run_shrink(args, parser)

    if not args.alt:
        if not sys.stdin or not sys.stdin.isatty():
            parser.print_help()
            return 2
        print(f"{TOOL} {VERSION}\n")
        args.alt = ask("Basis-Export (alte Datei)")
        if not args.neu:
            args.neu = ask("Neuer Export")

    options = Options(
        profile=args.profile,
        out=Path(args.out).expanduser() if args.out else None,
        text=args.text is not None,
        text_path=Path(args.text).expanduser() if args.text not in (None, "__auto__") else None,
        update_baseline=not args.no_baseline_update,
        force_session=args.force_session,
        force_baseline=args.force_baseline,
        allow_shrink=args.allow_shrink,
        first_run=args.first_run,
    )

    try:
        plan = analyze(Path(args.alt).expanduser(), Path(args.neu).expanduser(), options)
        result = apply(plan)
    except SessionDeltaError as exc:
        print(f"\nFEHLER: {exc}", file=sys.stderr)
        return exc.exit_code
    except OSError as exc:
        print(f"\nFEHLER beim Dateizugriff: {exc}", file=sys.stderr)
        return 5

    if args.json:
        print(_json_out(result))
    elif not args.quiet:
        print(_human(result))

    if result.blocked_reason and not result.baseline_updated:
        return 3
    return 0


def _pause(status: int) -> None:
    if not getattr(sys, "frozen", False) or os.environ.get("SESSIONDELTA_NO_PAUSE") == "1":
        return
    if "--no-pause" in sys.argv or (status == 0 and len(sys.argv) > 1):
        return
    try:
        if sys.stdin and sys.stdin.isatty() and sys.stdout.isatty():
            input("\nEnter zum Schliessen ...")
    except (EOFError, OSError):
        pass
