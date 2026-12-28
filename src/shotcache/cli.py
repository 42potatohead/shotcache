"""Command line entry point."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .engine import export_artifact, plan, run
from .model import ShotCacheError, load_project
from .storage import Cache


def _print_rows(rows: list[dict]) -> None:
    for row in rows:
        seconds = f" ({row['seconds']:.3f}s)" if "seconds" in row else ""
        print(f"{row['status']:<8} {row['node']:<24} {row.get('reason', '')}{seconds}")
        for label, path in row.get("outputs", {}).items():
            print(f"         {label}: {path}")


def _print_report(report: dict) -> None:
    _print_rows(report["nodes"])
    counts = {status: sum(n["status"] == status for n in report["nodes"])
              for status in ("BUILT", "HIT", "FAILED")}
    print(f"\n{report['status'].upper()}: {counts['BUILT']} built, {counts['HIT']} cache hits, "
          f"{counts['FAILED']} failed; {report['elapsed_seconds']:.3f}s elapsed.")
    if "error" in report:
        print(report["error"], file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="shotcache", description="Incremental builds for creative media.")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)
    for verb in ("plan", "run", "report"):
        cmd = sub.add_parser(verb)
        cmd.add_argument("-f", "--file", type=Path, default=Path("shotcache.json"), help="manifest file")
        cmd.add_argument("--json", action="store_true", help="machine-readable result")
        if verb != "report":
            cmd.add_argument("targets", nargs="*", help="optional node targets (include prerequisites)")
        if verb == "run":
            cmd.add_argument("--allow-commands", action="store_true", help="allow arbitrary trusted local commands")
            cmd.add_argument("--allow-comfyui", action="store_true", help="allow local ComfyUI submissions")
            cmd.add_argument("--resume-pending", action="append", default=[], metavar="NODE",
                             help="collect an acknowledged pending job without submitting again")
            cmd.add_argument("--retry-ambiguous", action="append", default=[], metavar="NODE",
                             help="acknowledge risk and explicitly resubmit unfinished ComfyUI work")
    export = sub.add_parser("export", help="copy a verified cached artifact without building")
    export.add_argument("-f", "--file", type=Path, default=Path("shotcache.json"), help="manifest file")
    export.add_argument("reference", metavar="NODE:OUTPUT", help="node and output label")
    export.add_argument("destination", type=Path, help="new filename outside the cache")
    for verb, help_text in (("cache-info", "show cache storage usage without building"),
                            ("prune-quarantine", "preview removal of quarantined corrupt cache objects")):
        cmd = sub.add_parser(verb, help=help_text)
        cmd.add_argument("-f", "--file", type=Path, default=Path("shotcache.json"), help="manifest file")
        cmd.add_argument("--json", action="store_true", help="machine-readable result")
        if verb == "prune-quarantine":
            cmd.add_argument("--apply", action="store_true", help="actually remove safe quarantined objects")
    args = parser.parse_args(argv)
    try:
        project = load_project(args.file)
        if args.command in {"cache-info", "prune-quarantine"}:
            cache = Cache(project.root)
            if args.command == "cache-info":
                result = cache.inventory()
                if args.json:
                    print(json.dumps(result, indent=2))
                else:
                    for label, group in result.items():
                        print(f"{label:<12} {group['entries']:>6} entries, {group['bytes']:>12,} bytes"
                              f" ({group['unsafe']} unsafe files/links skipped)")
            else:
                result = cache.prune_quarantine(apply=args.apply)
                if args.json:
                    print(json.dumps(result, indent=2))
                else:
                    prefix = "Removed" if args.apply else "Would remove"
                    print(f"{prefix} {len(result['entries'])} quarantined objects ({result['bytes']:,} bytes).")
                    if not args.apply:
                        print("Dry run only; use --apply to confirm. Live objects, pending jobs and staging are untouched.")
            return 0
        if args.command == "export":
            print(export_artifact(project, args.reference, args.destination))
            return 0
        if args.command == "plan":
            rows = plan(project, args.targets)
            if args.json:
                print(json.dumps(rows, indent=2))
            else:
                _print_rows(rows)
            return 0
        if args.command == "run":
            report = run(project, args.targets, allow_commands=args.allow_commands, allow_comfyui=args.allow_comfyui,
                         retry_ambiguous=args.retry_ambiguous, resume_pending=args.resume_pending)
            if args.json:
                print(json.dumps(report, indent=2))
            else:
                _print_report(report)
            return 0 if report["status"] == "success" else 130 if report["status"] == "interrupted" else 1
        report = Cache(project.root).load_report()
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            _print_report(report)
        return 0
    except (ShotCacheError, OSError) as exc:
        print(f"shotcache: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("shotcache: interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
