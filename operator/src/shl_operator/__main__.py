"""`shl-operator run` starts the loop; `shl-operator check-runbooks DIR` validates YAML."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="shl-operator")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run", help="watch the stack and heal it")
    chk = sub.add_parser("check-runbooks", help="validate runbook YAML")
    chk.add_argument("path", type=Path)
    args = p.parse_args(argv)

    if args.cmd == "check-runbooks":
        from .actions import REGISTRY
        from .runbooks import Library, RunbookError

        try:
            lib = Library.load_dir(args.path, REGISTRY)
        except RunbookError as exc:
            print(f"invalid: {exc}", file=sys.stderr)
            return 1
        for name, rb in sorted(lib.by_name.items()):
            print(f"{name:24} match={','.join(rb.match):30} steps={len(rb.steps)}")
        return 0

    from .service import Settings, build, serve

    settings = Settings.from_env()
    op = build(settings)
    serve(op, settings.port)
    print(f'{{"level":"info","msg":"operator up","dry_run":{str(settings.dry_run).lower()}}}')
    op.loop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
