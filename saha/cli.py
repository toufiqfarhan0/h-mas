"""CLI entry point for Saha."""
from __future__ import annotations

import argparse
from dataclasses import replace

from .server import run_server
from .settings import load_settings


def main() -> None:
    parser = argparse.ArgumentParser(prog="saha", description="Voice companion for an aging parent on Fly.io Sprites")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="Run Saha server and calm-care web app")
    serve.add_argument("--host", default=None)
    serve.add_argument("--port", type=int, default=None)
    args = parser.parse_args()

    settings = load_settings()
    if args.command == "serve":
        overrides = {}
        if args.host:
            overrides["host"] = args.host
        if args.port:
            overrides["port"] = args.port
        if overrides:
            settings = replace(settings, **overrides)
        run_server(settings)


if __name__ == "__main__":
    main()
