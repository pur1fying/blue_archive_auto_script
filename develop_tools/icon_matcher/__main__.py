"""Unified developer CLI for BAAS icon matcher maintenance.

Usage::
    python -m develop_tools.icon_matcher <capture|sync-schaledb|calibrate|eval|sync-hf|smoke> [options]
"""

from __future__ import annotations

import argparse
import sys

from develop_tools.icon_matcher import calibrate, capture, eval_benchmark, smoke, sync_hf, sync_schaledb


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m develop_tools.icon_matcher",
        description="BAAS icon-matcher developer toolchain (capture, SchaleDB sync, calibration, eval, HF sync, smoke).",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    capture.register_subparser(sub)
    sync_schaledb.register_subparser(sub)
    calibrate.register_subparser(sub)
    eval_benchmark.register_subparser(sub)
    sync_hf.register_subparser(sub)
    smoke.register_subparser(sub)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
