"""Command line: ``botwalk package.module:dispatcher``."""

from __future__ import annotations

import argparse
import asyncio
import importlib
import inspect
import logging
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from aiogram import Dispatcher

from . import __version__
from .crawler import Report, crawl
from .report import to_json, to_mermaid, to_text


class UsageError(Exception):
    pass


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="botwalk",
        description="Click through every button of an aiogram 3 bot and report what is broken.",
        epilog="Handlers really run: point the bot at a test database and test services.",
    )
    parser.add_argument("target", help="module:name of a Dispatcher or of a function returning one")
    parser.add_argument(
        "--start",
        action="append",
        metavar="TEXT",
        help="first message; repeatable (default: /start)",
    )
    parser.add_argument(
        "--input",
        action="append",
        default=[],
        metavar="STATE=TEXT",
        help='what to type in an FSM state, e.g. "Order:name=Ivan"',
    )
    parser.add_argument("--parse-mode", help="default parse mode of your bot, e.g. HTML")
    parser.add_argument("--max-depth", type=int, default=8)
    parser.add_argument("--max-steps", type=int, default=300)
    parser.add_argument("--timeout", type=float, default=5.0, help="seconds per step")
    parser.add_argument(
        "--no-startup", action="store_true", help="do not run startup/shutdown hooks"
    )
    parser.add_argument("--strict", action="store_true", help="exit with 1 on warnings too")
    parser.add_argument("--json", action="store_true", help="print JSON")
    parser.add_argument(
        "--map", metavar="FILE", help="write a Mermaid map of the menu (.md or .mmd)"
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="show the bot's own logs")
    parser.add_argument("--version", action="version", version=__version__)
    return parser


async def load(target: str) -> Dispatcher:
    module_name, _, name = target.partition(":")
    if not name:
        raise UsageError("target must look like package.module:dispatcher")
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError as error:
        # Only a missing target is a typo; a missing dependency of the bot is not.
        if error.name and (module_name + ".").startswith(error.name + "."):
            raise UsageError(f"cannot import {module_name!r}") from error
        raise
    found = getattr(module, name, None)
    if found is None:
        raise UsageError(f"{module_name!r} has no {name!r}")
    if not isinstance(found, Dispatcher) and callable(found):
        found = found()
        if inspect.isawaitable(found):
            found = await found
    if not isinstance(found, Dispatcher):
        raise UsageError(f"{target!r} is not an aiogram Dispatcher")
    return found


async def _run(args: argparse.Namespace) -> Report:
    inputs = {}
    for item in args.input:
        state, sign, text = item.partition("=")
        if not sign:
            raise UsageError(f"--input {item!r} must look like STATE=TEXT")
        inputs[state] = text
    return await crawl(
        await load(args.target),
        start=args.start or ["/start"],
        inputs=inputs,
        parse_mode=args.parse_mode,
        max_depth=args.max_depth,
        max_steps=args.max_steps,
        timeout=args.timeout,
        startup=not args.no_startup,
    )


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if not args.verbose:
        logging.disable(logging.CRITICAL)
    sys.path.insert(0, os.getcwd())
    try:
        report = asyncio.run(_run(args))
    except UsageError as error:
        print(f"botwalk: {error}", file=sys.stderr)
        return 2
    if args.map:
        chart = to_mermaid(report)
        if not args.map.endswith(".mmd"):
            chart = f"```mermaid\n{chart}```\n"
        Path(args.map).write_text(chart, encoding="utf-8")
    print(to_json(report) if args.json else to_text(report))
    return int(not report.ok or (args.strict and bool(report.issues)))
