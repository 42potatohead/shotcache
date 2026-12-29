"""Command line entry point."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .demo import run_demo
from .engine import export_artifact, plan, run
from .model import ShotCacheError, load_project
from .reporting import html_report, pending_jobs
from .retention import retention_plan
from .storage import Cache
from .workflows import import_workflow, inspect_workflow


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
    demo = sub.add_parser("demo", help="create and run a synthetic FFmpeg demo in a new directory")
    demo.add_argument("directory", type=Path, metavar="NEW_DIRECTORY",
                      help="new directory with an existing parent; never overwrite files")
    demo.add_argument("--json", action="store_true", help="machine-readable demo summary")
    inspect = sub.add_parser("comfy-inspect", help="list node IDs and bindable inputs in an API-format workflow")
    inspect.add_argument("workflow", type=Path, help="ComfyUI API export JSON")
    inspect.add_argument("--json", action="store_true", help="machine-readable mapping (no input values)")
    importer = sub.add_parser("comfy-import", help="scaffold a project from a ComfyUI API export")
    importer.add_argument("workflow", type=Path)
    importer.add_argument("directory", type=Path, metavar="NEW_DIRECTORY")
    importer.add_argument("--runtime", required=True, help="pin the local server/model environment (not credentials)")
    importer.add_argument("--endpoint", default="http://127.0.0.1:8188")
    importer.add_argument("--output-node", help="saved output node ID; automatic for one SaveImage")
    importer.add_argument("--output", default="image.png", help="output filename")
    importer.add_argument("--shots", type=int, default=1)
    importer.add_argument("--text", action="append", default=[], metavar="NODE:INPUT")
    importer.add_argument("--seed", metavar="NODE:INPUT", help="optional integer seed to increment per shot")
    for verb in ("plan", "run", "report"):
        cmd = sub.add_parser(verb)
        cmd.add_argument("-f", "--file", type=Path, default=Path("shotcache.json"), help="manifest file")
        output = cmd.add_mutually_exclusive_group()
        output.add_argument("--json", action="store_true", help="machine-readable result")
        if verb == "report":
            output.add_argument("--html", action="store_true", help="write a portable HTML document to stdout")
        if verb != "report":
            cmd.add_argument("targets", nargs="*", help="optional node targets (include prerequisites)")
        if verb == "run":
            cmd.add_argument("--jobs", type=int, default=1, metavar="N", help="parallel ready-node limit (1–32; default 1)")
            cmd.add_argument("--cpu-slots", type=int, help="declared CPU scheduling slots; defaults to jobs")
            cmd.add_argument("--gpu-mib", type=int, help="declared GPU memory budget in MiB")
            cmd.add_argument("--expensive-slots", type=int, default=1, help="concurrent expensive actions (default 1)")
            cmd.add_argument("--allow-adapters", action="store_true", help="allow trusted external adapter programs")
            cmd.add_argument("--allow-commands", action="store_true", help="allow arbitrary trusted local commands")
            cmd.add_argument("--allow-comfyui", action="store_true", help="allow local ComfyUI submissions")
            cmd.add_argument("--allow-remote-tts", action="store_true",
                             help="allow sending missing narration to the selected provider; charges may apply")
            cmd.add_argument("--resume-pending", action="append", default=[], metavar="NODE",
                             help="collect an acknowledged pending job without submitting again")
            cmd.add_argument("--retry-ambiguous", action="append", default=[], metavar="NODE",
                             help="acknowledge duplicate cost risk and resubmit unfinished ComfyUI/remote TTS work")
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
    retention = sub.add_parser("retention-plan", help="review old cache objects and stages without deleting anything")
    retention.add_argument("-f", "--file", type=Path, default=Path("shotcache.json"), help="manifest file")
    retention.add_argument("--older-than-days", type=int, default=30, metavar="DAYS",
                           help="minimum age since last modification (default: 30)")
    retention.add_argument("--json", action="store_true", help="machine-readable result")
    evict = sub.add_parser("cache-evict", help="preview or apply an explicit historical-object budget")
    evict.add_argument("-f", "--file", type=Path, default=Path("shotcache.json"))
    evict.add_argument("--max-bytes", type=int, required=True)
    evict.add_argument("--older-than-days", type=int, default=30)
    evict.add_argument("--protect-manifest", type=Path, action="append", default=[])
    evict.add_argument("--apply", action="store_true")
    for verb in ("cache-pack", "cache-unpack"):
        cmd = sub.add_parser(verb, help="transfer verified complete cache objects only")
        cmd.add_argument("-f", "--file", type=Path, default=Path("shotcache.json"))
        cmd.add_argument("directory", type=Path)
    dashboard = sub.add_parser("dashboard", help="serve a local read-only live build dashboard")
    dashboard.add_argument("-f", "--file", type=Path, default=Path("shotcache.json"))
    dashboard.add_argument("--port", type=int, default=0, help="loopback port (default: automatic)")
    pending = sub.add_parser("pending", help="inspect unresolved job receipts without submission")
    pending.add_argument("-f", "--file", type=Path, default=Path("shotcache.json"), help="manifest file")
    pending.add_argument("--json", action="store_true", help="machine-readable result")
    pending.add_argument("--check-server", action="store_true",
                         help="read history/queue from matching trusted local ComfyUI endpoints")
    args = parser.parse_args(argv)
    try:
        if args.command == "demo":
            summary = run_demo(args.directory)
            if args.json:
                print(json.dumps(summary, indent=2))
            else:
                for row in summary["rounds"]:
                    print(f"{row['phase']:<8} {row['built']} built, {row['hit']} cache hits, "
                          f"{row['failed']} failed ({row['elapsed_seconds']:.3f}s)")
                print(f"Demo project: {args.directory.resolve()}")
                print("Watch film.mp4; open report.html for the final run; see demo-summary.json for all three.")
            return 0
        if args.command == "comfy-inspect":
            rows = inspect_workflow(args.workflow)
            if args.json:
                print(json.dumps(rows, indent=2))
            else:
                for row in rows:
                    print(f"{json.dumps(row['node'])} {json.dumps(row['class_type'])}: "
                          + ", ".join(f"{json.dumps(k)} ({v})" for k, v in row["inputs"].items()))
            return 0
        if args.command == "comfy-import":
            path = import_workflow(args.workflow, args.directory, runtime=args.runtime, endpoint=args.endpoint,
                                   output_node=args.output_node, output=args.output, shots=args.shots,
                                   text_fields=args.text, seed_field=args.seed)
            print(path)
            return 0
        if args.command == "dashboard":
            from .dashboard import serve
            serve(args.file, args.port)
            return 0
        project = load_project(args.file)
        if args.command in {"cache-evict", "cache-pack", "cache-unpack"}:
            from .cache_management import evict, pack, unpack
            if args.command == "cache-evict":
                result = evict(project, max_bytes=args.max_bytes, older_than_days=args.older_than_days,
                               other_manifests=args.protect_manifest, apply=args.apply)
            elif args.command == "cache-pack":
                result = pack(project, args.directory)
            else:
                result = unpack(project, args.directory)
            print(json.dumps(result, indent=2))
            return 0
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
        if args.command == "retention-plan":
            result = retention_plan(project, older_than_days=args.older_than_days)
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                print("Advisory only; nothing will be deleted.")
                for reason in result["blockers"]:
                    print(f"Hold: {reason}")
                for group in ("objects", "staging"):
                    for item in result[group]:
                        label = json.dumps(item["name"], ensure_ascii=True)
                        print(f"{item['status'].upper():<8} {group}/{label}: "
                              f"{item['bytes']:,} bytes ({item['reason']})")
                print(f"Review candidates: {result['review_bytes']:,} logical bytes.")
            return 0
        if args.command == "pending":
            rows = pending_jobs(project, check_server=args.check_server)
            if args.json:
                print(json.dumps(rows, indent=2))
            else:
                for row in rows:
                    print(f"{row['node']}: {row['state']}"
                          + (f" ({row['remote']})" if "remote" in row else "")
                          + (f" prompt={row['prompt_id']}" if "prompt_id" in row else ""))
                if not rows:
                    print("No pending job receipts.")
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
                         retry_ambiguous=args.retry_ambiguous, resume_pending=args.resume_pending,
                         allow_remote_tts=args.allow_remote_tts, jobs=args.jobs, allow_adapters=args.allow_adapters,
                         cpu_slots=args.cpu_slots, gpu_mib=args.gpu_mib, expensive_slots=args.expensive_slots)
            if args.json:
                print(json.dumps(report, indent=2))
            else:
                _print_report(report)
            return 0 if report["status"] == "success" else 130 if report["status"] == "interrupted" else 1
        report = Cache(project.root).load_report()
        if args.json:
            print(json.dumps(report, indent=2))
        elif args.html:
            document = html_report(report)
            # Force UTF-8 for redirected files even on Windows legacy locales.
            if hasattr(sys.stdout, "buffer"):
                sys.stdout.buffer.write((document + "\n").encode("utf-8"))
            else:
                print(document)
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
