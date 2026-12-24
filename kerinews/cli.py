"""Command line: `python -m kerinews collect|build|run|remove`."""

from __future__ import annotations

import argparse
from pathlib import Path

from . import util
from .config import ROOT, load_config


def _date(value: str):
    dt = util.parse_date(value)
    if dt is None:
        raise argparse.ArgumentTypeError(f"not a date: {value!r} (use YYYY-MM-DD)")
    return dt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kerinews", description="Collect, archive and publish KERI news.")
    parser.add_argument("--config", help="path to sources.yaml")
    sub = parser.add_subparsers(dest="command", required=True)

    def collect_args(p):
        g = p.add_mutually_exclusive_group()
        g.add_argument("--since", type=_date, help="start of window (default: previous run)")
        g.add_argument("--days", type=float, help="window length in days ending now")
        p.add_argument("--only", help="comma-separated source ids, e.g. github,confluence")
        p.add_argument("--no-ai", action="store_true", help="skip AI summaries")
        p.add_argument("--dry-run", action="store_true", help="do not write the archive or state")

    collect_args(sub.add_parser("collect", help="collect news and archive this run"))
    build = sub.add_parser("build", help="render the static site from the archive")
    build.add_argument("--out", default=str(ROOT / "dist"))
    run = sub.add_parser("run", help="collect, then build")
    collect_args(run)
    run.add_argument("--out", default=str(ROOT / "dist"))
    remove = sub.add_parser("remove", help="delete an archived run; removing the latest run also undoes it, "
                                           "so the next update collects its period again")
    remove.add_argument("run_id", help="e.g. 2026-12-24T0838Z, or 'all' to empty the archive and start fresh")

    args = parser.parse_args(argv)
    if args.command == "remove":
        from . import archive

        try:
            print(archive.remove_run(args.run_id.strip()))
        except ValueError as e:
            parser.exit(1, f"kerinews: {e}\n")
        return 0
    config = load_config(args.config)
    if args.command in ("collect", "run"):
        from .collect import SOURCES, collect

        only = [s.strip() for s in args.only.split(",") if s.strip()] if args.only else None
        unknown = sorted(set(only or []) - {key for key, _, _ in SOURCES})
        if unknown:
            parser.error(f"unknown source id(s): {', '.join(unknown)}; choose from "
                         + ", ".join(key for key, _, _ in SOURCES))
        collect(config, since=args.since, days=args.days, use_ai=not args.no_ai, save=not args.dry_run, only=only)
    if args.command in ("build", "run"):
        from .render import build_site

        out = build_site(config, Path(args.out))
        print(f"Site written to {out}")
    return 0
