"""`shl-chaos <fault> [options]` talks to the chaos endpoint; `shl-chaos serve` runs it."""

from __future__ import annotations

import argparse
import json
import os
import sys

import httpx

from .faults import NAMES


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="shl-chaos", description="Break the lab on purpose.")
    p.add_argument("--url", default=os.environ.get("SHL_CHAOS_URL", "http://localhost:8090"))
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve", help="run the HTTP endpoint (inside the stack)")
    sub.add_parser("list", help="list faults and what was injected")
    sub.add_parser("reset", help="release locks held by slow-db")
    for name in NAMES:
        f = sub.add_parser(name, help=f"inject {name}")
        f.add_argument("--target")
        f.add_argument("--n", type=int)
        f.add_argument("--seconds", type=int)
        f.add_argument("--mb-per-s", type=int, dest="mb_per_s")
        f.add_argument("--ratio", type=float)
    args = p.parse_args(argv)

    if args.cmd == "serve":
        from .server import serve

        serve(int(os.environ.get("CHAOS_PORT", "8090")))
        return 0
    try:
        if args.cmd == "list":
            r = httpx.get(f"{args.url}/faults", timeout=10)
        elif args.cmd == "reset":
            r = httpx.post(f"{args.url}/reset", timeout=10)
        else:
            params = {
                k: v
                for k in ("target", "n", "seconds", "mb_per_s", "ratio")
                if (v := getattr(args, k, None)) is not None
            }
            r = httpx.post(f"{args.url}/faults/{args.cmd}", params=params, timeout=30)
    except httpx.HTTPError as exc:
        print(f"chaos endpoint unreachable at {args.url}: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(r.json(), indent=2))
    return 0 if r.is_success else 1


if __name__ == "__main__":
    raise SystemExit(main())
