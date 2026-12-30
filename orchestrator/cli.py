"""Command-line entry point for Promise Ledger."""
from __future__ import annotations

import argparse
import json

from .pipeline import PromisePipeline
from .server import run_server
from .settings import load_settings
from .storage import Storage


def main() -> None:
    parser = argparse.ArgumentParser(prog="promise-ledger", description="Audio-vs-document contradiction verifier")
    sub = parser.add_subparsers(dest="command", required=True)

    serve_p = sub.add_parser("serve", help="Start the Promise Ledger HTTP server and web UI")
    serve_p.add_argument("--host", default=None)
    serve_p.add_argument("--port", type=int, default=None)

    sub.add_parser("seed", help="Seed local sample disputes into SQLite")
    sub.add_parser("drill", help="Run a sandbox canary/egress drill and print JSON")
    sub.add_parser("status", help="Print connector and sandbox health status")

    args = parser.parse_args()
    settings = load_settings()

    if args.command == "serve":
        overrides = {}
        if args.host:
            overrides["host"] = args.host
        if args.port:
            overrides["port"] = args.port
        if overrides:
            from dataclasses import replace
            settings = replace(settings, **overrides)
        run_server(settings)
        return

    storage = Storage(settings.db_path)
    pipeline = PromisePipeline(settings, storage)
    try:
        if args.command == "seed":
            count = pipeline.ensure_seeded()
            print(f"Seeded {count} sample cases into {settings.db_path}")
        elif args.command == "drill":
            print(json.dumps(pipeline.run_sandbox_drill(), indent=2))
        elif args.command == "status":
            print(
                json.dumps(
                    {
                        "mode": settings.mode,
                        "cases": len(storage.list_cases()),
                        "connectors": settings.connector_status(),
                        "sandbox": pipeline.sandbox.health(),
                    },
                    indent=2,
                )
            )
    finally:
        storage.close()


if __name__ == "__main__":
    main()
