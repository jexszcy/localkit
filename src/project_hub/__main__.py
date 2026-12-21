"""Entry point for `python -m project_hub` and the packaged executable."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from . import __version__


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="LocalKit", description="Local-only desktop tools.")
    parser.add_argument("--version", action="store_true", help="Show the version and exit.")
    parser.add_argument("--self-check", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--smoke-test", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--optimizer-worker", metavar="RUN_ID", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    if args.optimizer_worker:  # elevated helper for Machine Optimizer; no window
        from .core.optimizer import run_worker

        return run_worker(args.optimizer_worker)

    if args.version:
        if sys.stdout is not None:
            print(f"LocalKit {__version__}")
        return 0

    if args.self_check:
        from .selfcheck import run_self_check

        ok, message = run_self_check()
        if sys.stdout is not None:
            print(message)
        else:
            # Windowed exe has no console; the build script can request a log file.
            log_path = os.environ.get("PROJECT_HUB_SELFCHECK_LOG")
            if log_path:
                try:
                    Path(log_path).write_text(message, encoding="utf-8")
                except OSError:
                    pass
        if not ok and sys.stderr is not None:
            print(message, file=sys.stderr)
        return 0 if ok else 1

    from .app import run

    qt_argv = [sys.argv[0]] if argv is not None else None
    return run(qt_argv, smoke_test=args.smoke_test)


if __name__ == "__main__":
    raise SystemExit(main())
