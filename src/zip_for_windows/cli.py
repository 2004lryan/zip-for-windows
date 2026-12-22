"""Command line: ``zipwin PATH...``."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import zipfile
from typing import List, Optional, Sequence

from . import __version__, quickaction
from .core import CODEPAGES, Options, check_archive, codepage_for_languages, make_zip, preferred_languages


def config_excludes() -> List[str]:
    """Glob patterns from ``$XDG_CONFIG_HOME/zip-for-windows/exclude`` (one per line, ``#`` comments)."""
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    path = os.path.join(base, "zip-for-windows", "exclude")
    try:
        with open(path, encoding="utf-8") as f:
            return [line.strip() for line in f if line.strip() and not line.lstrip().startswith("#")]
    except FileNotFoundError:
        return []


def _osascript(*lines: str, args: Sequence[str] = ()) -> None:
    if sys.platform != "darwin":
        return
    cmd = ["/usr/bin/osascript"]
    for line in ("on run argv", *lines, "end run"):
        cmd += ["-e", line]
    subprocess.run(cmd + list(args), capture_output=True)


def notify(title: str, text: str) -> None:
    _osascript("display notification (item 1 of argv) with title (item 2 of argv)", args=[text, title])


def alert(text: str) -> None:
    _osascript(
        'display alert "The archive was not created" message (item 1 of argv) as critical',
        args=[text],
    )


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="zipwin",
        description="Create ZIP archives on macOS whose file names read correctly on Windows.",
    )
    p.add_argument("paths", nargs="*", metavar="PATH", help="files and folders to compress")
    p.add_argument("-o", "--output", help="archive to write (default: next to the first item, Finder-style name)")
    p.add_argument(
        "--codepage",
        choices=["auto", *CODEPAGES],
        default="auto",
        help="legacy code page of the recipient's Windows; 'auto' follows your macOS language (default)",
    )
    p.add_argument(
        "--replace",
        choices=["auto", "fullwidth", "underscore"],
        default="auto",
        help='how to replace \\ : * ? " < > | in names; auto = fullwidth for CJK code pages, else underscore',
    )
    p.add_argument("--keep-hidden", action="store_true", help="keep files and folders whose names start with '.'")
    p.add_argument("--exclude", action="append", default=[], metavar="GLOB", help="leave out names matching GLOB")
    p.add_argument("--no-config", action="store_true", help="ignore ~/.config/zip-for-windows/exclude")
    p.add_argument("--notify", action="store_true", help="report through macOS notifications (Quick Action mode)")
    p.add_argument("-q", "--quiet", action="store_true", help="print only the archive path")
    p.add_argument(
        "--force", action="store_true", help="replace an existing -o archive or a same-titled Quick Action"
    )
    p.add_argument("--check", metavar="ZIP", help="report what would go wrong when ZIP is opened on Windows")
    p.add_argument("--install-quick-action", action="store_true", help="add a Finder Quick Action for zipwin")
    p.add_argument("--uninstall-quick-action", action="store_true", help="remove the Finder Quick Action")
    p.add_argument("--title", default=quickaction.DEFAULT_TITLE, help="menu title of the Quick Action")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def run_check(path: str) -> int:
    try:
        findings = check_archive(path)
    except (OSError, zipfile.BadZipFile) as exc:
        print(f"zipwin: cannot read {path}: {exc}", file=sys.stderr)
        return 2
    if not findings:
        print(f"{path}: no problems found")
        return 0
    for f in findings:
        print(f"{f.name}: {f.problem}")
    print(f"{len(findings)} problem(s) in {path}", file=sys.stderr)
    return 1


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.install_quick_action:
            path = quickaction.install(args.title, force=args.force)
            print(f"Installed {path}\nFinder: right-click a file → Quick Actions → {args.title}")
            return 0
        if args.uninstall_quick_action:
            removed = quickaction.uninstall(args.title, force=args.force)
            print("Removed" if removed else "Not installed", quickaction.workflow_path(args.title))
            return 0
    except quickaction.NotOurs as exc:
        print(f"zipwin: {exc}", file=sys.stderr)
        return 1
    if args.check:
        return run_check(args.check)
    if not args.paths:
        parser.print_usage(sys.stderr)
        print("zipwin: error: give at least one PATH", file=sys.stderr)
        return 2

    codepage = args.codepage
    if codepage == "auto":
        codepage = codepage_for_languages(preferred_languages())
    replace = args.replace
    if replace == "auto":
        replace = "underscore" if codepage == "utf-8" else "fullwidth"
    excludes = list(args.exclude) + ([] if args.no_config else config_excludes())

    try:
        options = Options(codepage=codepage, replace=replace, keep_hidden=args.keep_hidden, excludes=excludes)
        result = make_zip(args.paths, args.output, options, overwrite=args.force)
    except Exception as exc:  # report every failure the same way, in both modes
        message = f"{type(exc).__name__}: {exc}"
        print(f"zipwin: {message}", file=sys.stderr)
        if args.notify:
            alert(message)
        return 1

    print(result.path)
    if not args.quiet:
        print(
            f"{result.files} file(s), {result.directories} folder(s), names encoded as {codepage}",
            file=sys.stderr,
        )
        for old, new in result.renamed:
            print(f"renamed: {old} -> {new}", file=sys.stderr)
        for warning in result.warnings:
            print(f"warning: {warning}", file=sys.stderr)
    if args.notify:
        size = os.path.getsize(result.path)
        text = f"{os.path.basename(result.path)} ({size / 1048576:.1f} MB)"
        if result.warnings:
            text += f"; {len(result.warnings)} warning(s): {result.warnings[0]}"
        notify("Archive created", text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
