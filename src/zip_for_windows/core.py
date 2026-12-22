"""Build ZIP archives whose file names read correctly on Windows.

Finder's "Compress" writes UTF-8 file names without setting the UTF-8 flag (bit 11),
so Windows tools that fall back to the system code page show mojibake for every
non-ASCII name. This module writes each name in the recipient's legacy code page
when it fits (what Windows Explorer, WinRAR and most local tools read), adds the
Info-ZIP Unicode Path extra field (0x7075) carrying the UTF-8 original for tools
that understand it, and falls back to UTF-8 with the flag set for names the code
page cannot represent.
"""

from __future__ import annotations

import fnmatch
import os
import shutil
import stat
import struct
import subprocess
import sys
import time
import unicodedata
import zipfile
import zlib
from dataclasses import dataclass, field
from typing import Callable, Iterable, Iterator, List, Optional, Sequence, Tuple

UTF8_FLAG = 0x800
UNICODE_PATH_EXTRA = 0x7075

#: Code pages that Windows uses for the legacy ("ANSI"/"OEM") ZIP name encoding,
#: keyed by the name accepted on the command line.
CODEPAGES = {
    "gbk": "gbk",  # Simplified Chinese (cp936)
    "cp936": "gbk",
    "big5": "cp950",  # Traditional Chinese
    "cp950": "cp950",
    "shift_jis": "cp932",  # Japanese
    "cp932": "cp932",
    "cp949": "cp949",  # Korean
    "utf-8": "utf-8",  # no legacy code page: UTF-8 names with the flag set
}

#: macOS and Finder bookkeeping that never belongs in an archive sent to Windows.
MAC_METADATA = frozenset(
    {
        ".DS_Store",
        "__MACOSX",
        "Icon\r",
        ".localized",
        ".Spotlight-V100",
        ".Trashes",
        ".fseventsd",
        ".TemporaryItems",
        ".DocumentRevisions-V100",
        ".AppleDouble",
        ".AppleDB",
        ".AppleDesktop",
        ".VolumeIcon.icns",
        ".com.apple.timemachine.donotpresent",
    }
)

# DOS device names, as CPython's ntpath.isreserved lists them (superscript digits and the console names included).
_WINDOWS_RESERVED = (
    {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
    | {f"COM{d}" for d in "123456789\u00b9\u00b2\u00b3"}
    | {f"LPT{d}" for d in "123456789\u00b9\u00b2\u00b3"}
)
_FORBIDDEN = '\\:*?"<>|'
_FULLWIDTH = {c: chr(ord(c) + 0xFEE0) for c in _FORBIDDEN}
_FULLWIDTH["\\"] = "＼"


@dataclass
class Options:
    """How names are encoded and which files are left out."""

    codepage: str = "gbk"
    replace: str = "fullwidth"  # how to replace characters Windows forbids: "fullwidth" or "underscore"
    keep_hidden: bool = False
    excludes: Sequence[str] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if self.codepage not in CODEPAGES:
            raise ValueError(f"unknown code page {self.codepage!r}; choose one of {', '.join(CODEPAGES)}")
        if self.replace not in ("fullwidth", "underscore"):
            raise ValueError("replace must be 'fullwidth' or 'underscore'")

    @property
    def encoding(self) -> str:
        return CODEPAGES[self.codepage]


@dataclass
class Entry:
    source: str
    name: str  # name inside the archive, "/"-separated, directories end with "/"
    is_dir: bool


@dataclass
class Result:
    path: str
    files: int
    directories: int
    renamed: List[Tuple[str, str]]
    warnings: List[str]


# ---------------------------------------------------------------- language defaults


def preferred_languages() -> List[str]:
    """Return the user's preferred languages, most preferred first (macOS settings, then $LANG)."""
    langs: List[str] = []
    if sys.platform == "darwin":
        try:
            out = subprocess.run(
                ["/usr/bin/defaults", "read", "-g", "AppleLanguages"],
                capture_output=True,
                text=True,
                timeout=5,
            ).stdout
            langs = [part.strip().strip('",()') for part in out.split() if part.strip().strip('",()')]
        except (OSError, subprocess.SubprocessError):
            langs = []
    for var in ("LC_ALL", "LANG"):
        value = os.environ.get(var)
        if value and value not in ("C", "POSIX"):
            langs.append(value.split(".")[0].replace("_", "-"))
    return langs


def codepage_for_languages(langs: Iterable[str]) -> str:
    """Pick the Windows code page a recipient most likely uses, from the sender's language list."""
    for lang in langs:
        low = lang.lower()
        if low.startswith("zh"):
            if any(tag in low for tag in ("hant", "-tw", "-hk", "-mo")):
                return "big5"
            return "gbk"
        if low.startswith("ja"):
            return "shift_jis"
        if low.startswith("ko"):
            return "cp949"
        if low and not low.startswith("en"):
            # Other languages: Windows reads the UTF-8 flag, and their legacy code pages
            # (cp1252 and friends) cannot hold the characters that cause trouble anyway.
            return "utf-8"
    return "utf-8"


def default_archive_stem(langs: Iterable[str]) -> str:
    """Finder's name for an archive of several items: 归档 in Simplified Chinese, Archive otherwise."""
    for lang in langs:
        low = lang.lower()
        if low.startswith("zh") and not any(t in low for t in ("hant", "-tw", "-hk", "-mo")):
            return "归档"
        if low:
            break
    return "Archive"


# ---------------------------------------------------------------- names


def _same_file(a: str, b: str) -> bool:
    """True when both paths name one file, also on case-insensitive volumes and through hard links."""
    if os.path.abspath(a) == os.path.abspath(b):
        return True
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def windows_component(part: str, replace: str = "fullwidth") -> str:
    """Make one path component legal on Windows: NFC, no forbidden characters, no reserved names."""
    part = unicodedata.normalize("NFC", part)
    out = []
    for ch in part:
        if ch in _FORBIDDEN:
            out.append(_FULLWIDTH[ch] if replace == "fullwidth" else "_")
        elif ord(ch) < 32:
            out.append("_")
        else:
            out.append(ch)
    part = "".join(out).rstrip(" .")
    if not part:
        return "_"
    # Windows ignores spaces before the first dot when it matches device names ("nul .txt" is NUL).
    base = part.split(".", 1)[0].rstrip(" ")
    if base.upper() in _WINDOWS_RESERVED:
        part = base + "_" + part[len(base):]
    return part


def is_excluded(name: str, options: Options) -> bool:
    if name in MAC_METADATA or name.startswith("._"):
        return True
    if not options.keep_hidden and name.startswith("."):
        return True
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in options.excludes)


def _exclusion_reason(name: str, options: Options) -> str:
    """Why ``is_excluded`` left out an item the user selected by name."""
    if name in MAC_METADATA or name.startswith("._"):
        return "macOS metadata"
    if not options.keep_hidden and name.startswith("."):
        return "hidden; use --keep-hidden to keep it"
    return "matches an exclude pattern"


def _unstorable(path: str) -> str:
    """Why ``path`` is neither a file nor a folder to archive; raises OSError when it cannot be examined."""
    try:
        mode = os.stat(path).st_mode
    except PermissionError:
        raise
    except OSError:
        if os.path.islink(path):
            return "broken link"
        raise
    return "link to a folder" if stat.S_ISDIR(mode) else "not a regular file"


def _raise(error: OSError) -> None:
    raise error


def collect(
    items: Sequence[str], options: Options, skipped: Optional[List[str]] = None
) -> Iterator[Tuple[str, List[str], bool]]:
    """Yield (path on disk, archive path components, is_dir), sorted, skipping excluded names.

    ``skipped`` receives a line for everything left out that the options do not account for: links that
    cannot be stored, special files, and selected items whose own name is excluded. A folder that cannot
    be read raises, as an unreadable file does.
    """
    skipped = [] if skipped is None else skipped
    for item in items:
        item = os.path.abspath(item.rstrip("/") or "/")
        top = os.path.basename(item)
        if is_excluded(top, options):
            skipped.append(f"{top}: left out ({_exclusion_reason(top, options)})")
            continue
        if os.path.isdir(item) and not os.path.islink(item):
            yield item, [top], True
            for root, dirs, files in os.walk(item, onerror=_raise):
                rel = os.path.relpath(root, os.path.dirname(item)).split(os.sep)
                kept = sorted(d for d in dirs if not is_excluded(d, options))
                dirs[:] = [d for d in kept if not os.path.islink(os.path.join(root, d))]
                skipped += [f"{'/'.join(rel + [d])}: left out (link to a folder)" for d in kept if d not in dirs]
                for d in dirs:
                    yield os.path.join(root, d), rel + [d], True
                for f in sorted(files):
                    path = os.path.join(root, f)
                    if is_excluded(f, options):
                        continue
                    if os.path.isfile(path):
                        yield path, rel + [f], False
                    else:
                        skipped.append(f"{'/'.join(rel + [f])}: left out ({_unstorable(path)})")
        elif os.path.isfile(item):
            yield item, [top], False
        else:
            skipped.append(f"{top}: left out ({_unstorable(item)})")


def _windows_key(name: str, encoding: str) -> str:
    """The name as a code-page reader on Windows decodes it, lower-cased.

    A code page can store two characters as the same bytes (cp932 writes both 〜 and ～ as 0x8160),
    so two names that differ only there would land on one file when extracted.
    """
    raw, utf8 = encode_name(name, encoding)
    return raw.decode("utf-8" if utf8 else encoding).lower()


def plan(
    items: Sequence[str], options: Options, skipped: Optional[List[str]] = None
) -> Tuple[List[Entry], List[Tuple[str, str]]]:
    """Turn the selection into archive entries with Windows-safe names that stay unique on extraction."""
    entries: List[Entry] = []
    renamed: List[Tuple[str, str]] = []
    taken: set = set()
    mapped: dict = {}  # original parent path -> cleaned parent path
    for source, parts, is_dir in collect(items, options, skipped):
        parent = "/".join(parts[:-1])
        clean_parent = mapped.get(parent, parent)
        leaf = windows_component(parts[-1], options.replace)
        name = f"{clean_parent}/{leaf}" if clean_parent else leaf
        if _windows_key(name, options.encoding) in taken:
            stem, dot, ext = leaf.rpartition(".") if not is_dir and "." in leaf.strip(".") else (leaf, "", "")
            n = 2
            while True:
                candidate_leaf = f"{stem} ({n}){dot}{ext}"
                candidate = f"{clean_parent}/{candidate_leaf}" if clean_parent else candidate_leaf
                if _windows_key(candidate, options.encoding) not in taken:
                    name = candidate
                    break
                n += 1
        taken.add(_windows_key(name, options.encoding))
        original = "/".join(parts)
        if is_dir:
            mapped[original] = name
        if unicodedata.normalize("NFC", original) != name:
            renamed.append((original, name))
        entries.append(Entry(source, name + ("/" if is_dir else ""), is_dir))
    return entries, renamed


# ---------------------------------------------------------------- encoding


def unicode_path_field(name: str, header_bytes: bytes) -> bytes:
    """Info-ZIP Unicode Path extra field: version 1, CRC-32 of the header name, UTF-8 name."""
    data = struct.pack("<BI", 1, zlib.crc32(header_bytes) & 0xFFFFFFFF) + name.encode("utf-8")
    return struct.pack("<HH", UNICODE_PATH_EXTRA, len(data)) + data


def encode_name(name: str, encoding: str) -> Tuple[bytes, bool]:
    """Return (header bytes, needs UTF-8 flag) for one archive name."""
    try:
        return name.encode("ascii"), False
    except UnicodeEncodeError:
        pass
    if encoding != "utf-8":
        try:
            return name.encode(encoding), False
        except UnicodeEncodeError:
            pass
    return name.encode("utf-8"), True


class _WindowsZipInfo(zipfile.ZipInfo):
    """ZipInfo whose header name uses the legacy code page when the name fits."""

    __slots__ = ("_encoding",)

    def _encodeFilenameFlags(self):  # noqa: N802 - overrides CPython's private hook
        raw, utf8 = encode_name(self.filename, self._encoding)
        flags = (self.flag_bits | UTF8_FLAG) if utf8 else (self.flag_bits & ~UTF8_FLAG)
        return raw, flags


def _info(entry: Entry, encoding: str) -> zipfile.ZipInfo:
    st = os.stat(entry.source)
    stamp = time.localtime(st.st_mtime)[:6]
    if stamp[0] < 1980:
        stamp = (1980, 1, 1, 0, 0, 0)
    elif stamp[0] > 2107:
        stamp = (2107, 12, 31, 23, 59, 58)
    info = _WindowsZipInfo(entry.name, stamp)
    info._encoding = encoding
    info.create_system = 0  # MS-DOS attributes, so Windows does not apply Unix modes
    if entry.is_dir:
        info.external_attr = 0x10
        info.compress_type = zipfile.ZIP_STORED
    else:
        info.external_attr = 0x20
        info.compress_type = zipfile.ZIP_DEFLATED
        info.file_size = st.st_size
    raw, utf8 = encode_name(entry.name, encoding)
    if not utf8 and not entry.name.isascii():
        info.extra = unicode_path_field(entry.name, raw)
    return info


def unique_path(path: str) -> str:
    """Finder-style collision handling: "name.zip", "name 2.zip", "name 3.zip"…"""
    if not os.path.exists(path):
        return path
    stem, ext = os.path.splitext(path)
    n = 2
    while os.path.exists(f"{stem} {n}{ext}"):
        n += 1
    return f"{stem} {n}{ext}"


def default_output(items: Sequence[str], langs: Optional[Iterable[str]] = None) -> str:
    first = os.path.abspath(items[0].rstrip("/") or "/")
    parent = os.path.dirname(first)
    if len(items) == 1:
        stem = os.path.basename(first)  # Finder keeps the extension: "Report.docx.zip"
    else:
        stem = default_archive_stem(preferred_languages() if langs is None else langs)
    return unique_path(os.path.join(parent, stem + ".zip"))


def make_zip(
    items: Sequence[str],
    output: Optional[str] = None,
    options: Optional[Options] = None,
    progress: Optional[Callable[[Entry], None]] = None,
    overwrite: bool = False,
) -> Result:
    """Create a Windows-friendly ZIP of ``items`` and return what was written.

    The archive is written to a hidden temporary file next to the destination and renamed
    into place at the end, so a failure never leaves a half-written ZIP behind. An explicit
    ``output`` that already exists is replaced only with ``overwrite``; it may never be one of
    the items being compressed.
    """
    if not items:
        raise ValueError("nothing to compress")
    options = options or Options()
    for item in items:
        if not os.path.lexists(item):
            raise FileNotFoundError(item)
    out = os.path.abspath(output) if output else default_output(items)
    if any(_same_file(item, out) for item in items):
        raise ValueError(f"the output {out} is one of the items to compress")
    if output and os.path.exists(out) and not overwrite:
        raise FileExistsError(f"{out} exists; pass --force to replace it")
    warnings: List[str] = []
    entries, renamed = plan(items, options, warnings)
    if not entries:
        raise ValueError(f"nothing to compress: {'; '.join(warnings)}")
    warnings += [
        f"{e.name}: path is {len(e.name)} characters; Windows may refuse to extract paths near 260"
        for e in entries
        if len(e.name) > 200
    ]
    part = os.path.join(os.path.dirname(out), f".{os.path.basename(out)}.part-{os.getpid()}")
    try:
        with zipfile.ZipFile(part, "w", allowZip64=True) as zf:
            for entry in entries:
                info = _info(entry, options.encoding)
                if entry.is_dir:
                    zf.writestr(info, b"")
                else:
                    with open(entry.source, "rb") as src, zf.open(info, "w") as dst:
                        shutil.copyfileobj(src, dst, 1024 * 1024)
                if progress:
                    progress(entry)
        os.replace(part, out)
    except BaseException:
        if os.path.exists(part):
            os.remove(part)
        raise
    return Result(
        path=out,
        files=sum(not e.is_dir for e in entries),
        directories=sum(e.is_dir for e in entries),
        renamed=renamed,
        warnings=warnings,
    )


# ---------------------------------------------------------------- inspection


@dataclass
class Finding:
    name: str
    problem: str


def _raw_entries(path: str) -> Iterator[Tuple[bytes, int, bytes]]:
    """Yield (raw name, flag bits, extra) from the central directory without decoding names."""
    with zipfile.ZipFile(path) as zf:
        for info in zf.infolist():
            flags = info.flag_bits
            if flags & UTF8_FLAG:
                raw = info.filename.encode("utf-8")
            else:
                raw = info.orig_filename.encode("cp437")
            yield raw, flags, info.extra


def check_archive(path: str) -> List[Finding]:
    """List what would go wrong when this ZIP is opened on Windows."""
    findings: List[Finding] = []
    for raw, flags, extra in _raw_entries(path):
        unicode_name = _unicode_path(extra, raw)
        if flags & UTF8_FLAG:
            name = raw.decode("utf-8", "replace")
        elif unicode_name is not None:
            name = unicode_name
        else:
            try:
                name = raw.decode("utf-8")
                if not name.isascii():
                    findings.append(
                        Finding(name, "UTF-8 name without the UTF-8 flag; Windows shows it as mojibake")
                    )
            except UnicodeDecodeError:
                name = raw.decode("cp437")
        parts = [p for p in name.split("/") if p]
        if any(p in MAC_METADATA or p.startswith("._") for p in parts):
            findings.append(Finding(name, "macOS metadata the recipient does not need"))
        for p in parts:
            if windows_component(p) != unicodedata.normalize("NFC", p):
                findings.append(Finding(name, f"component {p!r} is not a legal Windows file name"))
                break
        if name != unicodedata.normalize("NFC", name):
            findings.append(Finding(name, "decomposed (NFD) characters; Windows may show them split apart"))
    return findings


def _unicode_path(extra: bytes, raw: bytes) -> Optional[str]:
    """The UTF-8 name from an Info-ZIP Unicode Path field, if present and matching ``raw``."""
    i = 0
    while i + 4 <= len(extra):
        tag, size = struct.unpack("<HH", extra[i : i + 4])
        body = extra[i + 4 : i + 4 + size]
        if tag == UNICODE_PATH_EXTRA and len(body) >= 5 and body[0] == 1:
            (crc,) = struct.unpack("<I", body[1:5])
            if crc == zlib.crc32(raw) & 0xFFFFFFFF:
                try:
                    return body[5:].decode("utf-8")
                except UnicodeDecodeError:
                    return None
        i += 4 + size
    return None
