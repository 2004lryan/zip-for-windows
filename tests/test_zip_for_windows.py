import os
import plistlib
import struct
import sys
import unicodedata
import zipfile
import zlib

import pytest

from zip_for_windows import Options, check_archive, make_zip
from zip_for_windows import cli, quickaction
from zip_for_windows.core import (
    UNICODE_PATH_EXTRA,
    UTF8_FLAG,
    codepage_for_languages,
    default_archive_stem,
    encode_name,
    windows_component,
)


def tree(root, files):
    for rel, data in files.items():
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)


def central_directory(path):
    """(raw name bytes, flag bits, extra) for every entry, read straight from the file."""
    with open(path, "rb") as f:
        data = f.read()
    end = data.rfind(b"PK\x05\x06")
    count, size, offset = struct.unpack("<HII", data[end + 10 : end + 20])
    out, pos = [], offset
    for _ in range(count):
        flags = struct.unpack("<H", data[pos + 8 : pos + 10])[0]
        n, m, k = struct.unpack("<HHH", data[pos + 28 : pos + 34])
        name = data[pos + 46 : pos + 46 + n]
        extra = data[pos + 46 + n : pos + 46 + n + m]
        out.append((name, flags, extra))
        pos += 46 + n + m + k
    return out


def unicode_field(extra):
    i = 0
    while i + 4 <= len(extra):
        tag, size = struct.unpack("<HH", extra[i : i + 4])
        if tag == UNICODE_PATH_EXTRA:
            body = extra[i + 4 : i + 4 + size]
            return body[0], struct.unpack("<I", body[1:5])[0], body[5:].decode("utf-8")
        i += 4 + size
    return None


# ------------------------------------------------------------------ names


@pytest.mark.parametrize(
    "given,fullwidth,underscore",
    [
        ("a:b.txt", "a：b.txt", "a_b.txt"),
        ('q?"<>|*.doc', "q？＂＜＞｜＊.doc", "q______.doc"),
        ("back\\slash", "back＼slash", "back_slash"),
        ("trailing. ", "trailing", "trailing"),
        ("...", "_", "_"),
        ("CON.txt", "CON_.txt", "CON_.txt"),
        ("com1", "com1_", "com1_"),
        ("console.txt", "console.txt", "console.txt"),
        ("CON .txt", "CON_ .txt", "CON_ .txt"),
        ("NUL .tar.gz", "NUL_ .tar.gz", "NUL_ .tar.gz"),
        ("COM\u00b9.txt", "COM\u00b9_.txt", "COM\u00b9_.txt"),
        ("LPT\u00b2", "LPT\u00b2_", "LPT\u00b2_"),
        ("CONIN$", "CONIN$_", "CONIN$_"),
        ("conout$.log", "conout$_.log", "conout$_.log"),
        ("COM0.txt", "COM0.txt", "COM0.txt"),
        ("tab\there", "tab_here", "tab_here"),
    ],
)
def test_windows_component(given, fullwidth, underscore):
    assert windows_component(given, "fullwidth") == fullwidth
    assert windows_component(given, "underscore") == underscore


@pytest.mark.skipif(not hasattr(__import__("ntpath"), "isreserved"), reason="ntpath.isreserved needs Python 3.13")
def test_no_name_is_left_reserved_by_cpython_rules():
    import ntpath

    names = ["CON", "con .txt", "Nul.tar.gz", "AUX  .x", "COM\u00b3", "lpt9.log", "CONIN$", "CONOUT$ .a", "PRN."]
    for name in names:
        assert ntpath.isreserved(name)
        assert not ntpath.isreserved(windows_component(name)), name


def test_nfd_names_become_nfc():
    decomposed = unicodedata.normalize("NFD", "Café 한글")
    assert decomposed != "Café 한글"
    assert windows_component(decomposed) == "Café 한글"


def test_encode_name_prefers_codepage_then_utf8():
    assert encode_name("plain.txt", "gbk") == (b"plain.txt", False)
    assert encode_name("报告.docx", "gbk") == ("报告.docx".encode("gbk"), False)
    assert encode_name("🎉.txt", "gbk") == ("🎉.txt".encode("utf-8"), True)
    assert encode_name("報告.txt", "cp950") == ("報告.txt".encode("cp950"), False)
    assert encode_name("報告.txt", "utf-8") == ("報告.txt".encode("utf-8"), True)


@pytest.mark.parametrize(
    "langs,expected",
    [
        (["zh-Hans-CN", "en-US"], "gbk"),
        (["zh-Hant-TW"], "big5"),
        (["zh-HK"], "big5"),
        (["ja-JP"], "shift_jis"),
        (["ko-KR"], "cp949"),
        (["en-US", "zh-Hans"], "gbk"),
        (["de-DE"], "utf-8"),
        ([], "utf-8"),
    ],
)
def test_codepage_for_languages(langs, expected):
    assert codepage_for_languages(langs) == expected


def test_default_archive_stem():
    assert default_archive_stem(["zh-Hans-CN"]) == "归档"
    assert default_archive_stem(["en-US"]) == "Archive"


# ------------------------------------------------------------------ archives


@pytest.fixture
def sample(tmp_path):
    root = tmp_path / "资料"
    tree(
        str(root),
        {
            "报告.docx": b"report",
            "子目录/嵌套 文件.txt": b"nested",
            "a:b.txt": b"colon",
            "🎉.txt": b"party",
            ".DS_Store": b"junk",
            "._报告.docx": b"junk",
            "__MACOSX/x": b"junk",
            ".hidden": b"hidden",
            ".git/config": b"git",
        },
    )
    return root


def test_gbk_archive_layout(sample, tmp_path):
    out = tmp_path / "out.zip"
    result = make_zip([str(sample)], str(out), Options(codepage="gbk"))
    assert result.path == str(out)
    entries = {raw: (flags, extra) for raw, flags, extra in central_directory(str(out))}

    report = "资料/报告.docx".encode("gbk")
    flags, extra = entries[report]
    assert not flags & UTF8_FLAG
    version, crc, unicode_name = unicode_field(extra)
    assert (version, crc, unicode_name) == (1, zlib.crc32(report), "资料/报告.docx")

    party = "资料/🎉.txt".encode("utf-8")
    assert entries[party][0] & UTF8_FLAG
    assert unicode_field(entries[party][1]) is None

    names = {raw.decode("gbk", "replace") for raw in entries}
    assert "资料/a：b.txt" in names
    assert "资料/子目录/" in names and "资料/子目录/嵌套 文件.txt" in names
    assert not any(".DS_Store" in n or "._" in n or "__MACOSX" in n or ".hidden" in n or ".git" in n for n in names)


@pytest.mark.skipif(sys.version_info < (3, 11), reason="metadata_encoding needs Python 3.11")
def test_gbk_archive_reads_back(sample, tmp_path):
    out = tmp_path / "out.zip"
    make_zip([str(sample)], str(out), Options(codepage="gbk"))
    with zipfile.ZipFile(out, metadata_encoding="gbk") as zf:
        assert zf.read("资料/报告.docx") == b"report"
        assert zf.read("资料/子目录/嵌套 文件.txt") == b"nested"
        assert zf.testzip() is None


def test_directory_attributes_and_dos_system(sample, tmp_path):
    out = tmp_path / "out.zip"
    make_zip([str(sample)], str(out), Options(codepage="gbk"))
    with zipfile.ZipFile(out) as zf:
        for info in zf.infolist():
            assert info.create_system == 0
            assert info.external_attr in (0x10, 0x20)


def test_utf8_mode_flags_every_non_ascii_name(sample, tmp_path):
    out = tmp_path / "out.zip"
    make_zip([str(sample)], str(out), Options(codepage="utf-8", replace="underscore"))
    with zipfile.ZipFile(out) as zf:
        names = zf.namelist()
        assert "资料/a_b.txt" in names
        for info in zf.infolist():
            assert bool(info.flag_bits & UTF8_FLAG) == (not info.filename.isascii())


def test_japanese_codepage(tmp_path):
    tree(str(tmp_path / "src"), {"資料.txt": b"x"})
    out = tmp_path / "jp.zip"
    make_zip([str(tmp_path / "src" / "資料.txt")], str(out), Options(codepage="shift_jis"))
    (raw, flags, extra), = central_directory(str(out))
    assert raw == "資料.txt".encode("cp932") and not flags & UTF8_FLAG
    assert unicode_field(extra)[2] == "資料.txt"


def test_keep_hidden_and_excludes(sample, tmp_path):
    out = tmp_path / "out.zip"
    make_zip([str(sample)], str(out), Options(codepage="utf-8", keep_hidden=True, excludes=["*.docx", ".git"]))
    with zipfile.ZipFile(out) as zf:
        names = zf.namelist()
    assert "资料/.hidden" in names
    assert not any(n.endswith(".docx") or "/.git" in n or ".DS_Store" in n for n in names)


def test_case_collisions_are_renamed(tmp_path):
    tree(str(tmp_path / "d"), {"a:b.txt": b"1", "a：b.txt": b"2", "Notes.txt": b"3"})
    os.rename(tmp_path / "d" / "Notes.txt", tmp_path / "d" / "NOTES.txt")
    (tmp_path / "d" / "notes.txt").write_bytes(b"4")
    out = tmp_path / "out.zip"
    result = make_zip([str(tmp_path / "d")], str(out), Options(codepage="utf-8", replace="fullwidth"))
    with zipfile.ZipFile(out) as zf:
        names = zf.namelist()
    lowered = [n.lower() for n in names]
    assert len(lowered) == len(set(lowered))
    assert "d/a：b (2).txt" in names
    assert any(new.endswith("(2).txt") for _, new in result.renamed)


def test_multiple_items_and_finder_names(tmp_path):
    tree(str(tmp_path), {"one.txt": b"1", "two.txt": b"2"})
    first = make_zip([str(tmp_path / "one.txt")])
    assert first.path == str(tmp_path / "one.txt.zip")
    second = make_zip([str(tmp_path / "one.txt")])
    assert second.path == str(tmp_path / "one.txt 2.zip")
    with zipfile.ZipFile(make_zip([str(tmp_path / "one.txt"), str(tmp_path / "two.txt")], str(tmp_path / "x.zip")).path) as zf:
        assert sorted(zf.namelist()) == ["one.txt", "two.txt"]


def test_failure_leaves_no_partial_file(tmp_path):
    tree(str(tmp_path / "d"), {".DS_Store": b"junk"})
    with pytest.raises(ValueError):
        make_zip([str(tmp_path / "d" / ".DS_Store")], str(tmp_path / "out.zip"))
    assert sorted(os.listdir(tmp_path)) == ["d"]
    with pytest.raises(FileNotFoundError):
        make_zip([str(tmp_path / "missing")])


# ------------------------------------------------------------------ check


def test_check_flags_finder_style_archive(tmp_path):
    out = tmp_path / "finder.zip"
    with zipfile.ZipFile(out, "w") as zf:
        info = zipfile.ZipInfo("报告.docx")
        zf.writestr(info, b"x")
        zf.writestr("__MACOSX/._报告.docx", b"junk")
    # Re-create the Finder bug: UTF-8 bytes with the UTF-8 flag cleared.
    data = bytearray(out.read_bytes())
    for sig in (b"PK\x03\x04", b"PK\x01\x02"):
        start = 0
        while (pos := data.find(sig, start)) != -1:
            flag_at = pos + (6 if sig == b"PK\x03\x04" else 8)
            flags = struct.unpack("<H", data[flag_at : flag_at + 2])[0] & ~UTF8_FLAG
            data[flag_at : flag_at + 2] = struct.pack("<H", flags)
            start = pos + 4
    out.write_bytes(bytes(data))
    problems = [f.problem for f in check_archive(str(out))]
    assert any("without the UTF-8 flag" in p for p in problems)
    assert any("macOS metadata" in p for p in problems)


def test_check_passes_own_output(sample, tmp_path):
    out = tmp_path / "out.zip"
    make_zip([str(sample)], str(out), Options(codepage="gbk"))
    assert check_archive(str(out)) == []


# ------------------------------------------------------------------ cli and quick action


def test_cli_creates_archive(sample, tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    (tmp_path / "config" / "zip-for-windows").mkdir(parents=True)
    (tmp_path / "config" / "zip-for-windows" / "exclude").write_text("# comment\n*.docx\n", encoding="utf-8")
    out = tmp_path / "cli.zip"
    assert cli.main([str(sample), "-o", str(out), "--codepage", "gbk"]) == 0
    assert capsys.readouterr().out.strip() == str(out)
    names = [raw.decode("gbk", "replace") for raw, _, _ in central_directory(str(out))]
    assert not any(n.endswith(".docx") for n in names)
    assert cli.main(["--check", str(out)]) == 0


def test_cli_without_paths_is_usage_error(capsys):
    assert cli.main([]) == 2


def test_output_is_not_overwritten_silently(tmp_path, capsys):
    tree(str(tmp_path), {"a.txt": b"1"})
    out = tmp_path / "out.zip"
    out.write_bytes(b"keep me")
    with pytest.raises(FileExistsError):
        make_zip([str(tmp_path / "a.txt")], str(out))
    assert out.read_bytes() == b"keep me"
    make_zip([str(tmp_path / "a.txt")], str(out), overwrite=True)
    assert zipfile.is_zipfile(out)
    with pytest.raises(ValueError, match="one of the items"):
        make_zip([str(out)], str(out), overwrite=True)
    # The same file under another name: a hard link, or another letter case on a case-insensitive volume.
    alias = tmp_path / "alias.zip"
    os.link(out, alias)
    with pytest.raises(ValueError, match="one of the items"):
        make_zip([str(out)], str(alias), overwrite=True)
    upper = tmp_path / "OUT.zip"
    if upper.exists():  # case-insensitive volume (macOS default, Windows)
        with pytest.raises(ValueError, match="one of the items"):
            make_zip([str(out)], str(upper), overwrite=True)
    assert zipfile.is_zipfile(out)
    assert cli.main([str(tmp_path / "a.txt"), "-o", str(out)]) == 1
    assert cli.main([str(tmp_path / "a.txt"), "-o", str(out), "--force"]) == 0


def test_check_reports_unreadable_archive(tmp_path, capsys):
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"not a zip")
    assert cli.main(["--check", str(bad)]) == 2
    assert cli.main(["--check", str(tmp_path / "missing.zip")]) == 2
    assert "cannot read" in capsys.readouterr().err


def test_quick_action_leaves_foreign_workflows_alone(tmp_path):
    foreign = tmp_path / "Compress for Windows.workflow" / "Contents"
    foreign.mkdir(parents=True)
    (foreign / "Info.plist").write_bytes(plistlib.dumps({"NSServices": []}))
    with pytest.raises(quickaction.NotOurs):
        quickaction.install(directory=str(tmp_path), executable="/x/zipwin")
    with pytest.raises(quickaction.NotOurs):
        quickaction.uninstall(directory=str(tmp_path))
    assert (foreign / "Info.plist").exists()
    path = quickaction.install(directory=str(tmp_path), executable="/x/zipwin", force=True)
    assert quickaction.is_ours(path)
    # A second install over its own bundle needs no --force.
    quickaction.install(directory=str(tmp_path), executable="/y/zipwin")


def test_quick_action_bundle(tmp_path):
    path = quickaction.install("Compress for Windows", directory=str(tmp_path), executable="/opt/bin/zipwin")
    with open(os.path.join(path, "Contents", "Info.plist"), "rb") as f:
        info = plistlib.load(f)
    assert info["NSServices"][0]["NSMenuItem"]["default"] == "Compress for Windows"
    with open(os.path.join(path, "Contents", "document.wflow"), "rb") as f:
        workflow = plistlib.load(f)
    commands = [
        a["action"]["ActionParameters"].get("COMMAND_STRING")
        for a in workflow["actions"]
        if "ActionParameters" in a["action"]
    ]
    assert '/opt/bin/zipwin --notify "$@" || true' in commands
    assert quickaction.uninstall("Compress for Windows", directory=str(tmp_path))
    assert not os.path.exists(path)


def test_names_that_one_code_page_stores_alike_are_kept_apart(tmp_path):
    tree(str(tmp_path / "src"), {"a\u301cb.txt": b"wave dash", "a\uff5eb.txt": b"fullwidth tilde"})
    out = tmp_path / "out.zip"
    result = make_zip([str(tmp_path / "src")], str(out), Options(codepage="shift_jis"))
    on_windows = [raw.decode("utf-8" if flags & 0x800 else "cp932") for raw, flags, _ in central_directory(str(out))]
    files = [n for n in on_windows if not n.endswith("/")]
    assert len({n.lower() for n in files}) == len(files) == 2
    assert ("src/a\uff5eb.txt", "src/a\uff5eb (2).txt") in result.renamed


# ------------------------------------------------------------------ nothing goes missing silently


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="needs a user the permission applies to")
def test_unreadable_folder_fails_instead_of_going_missing(tmp_path, capsys):
    tree(tmp_path, {"d/locked/important.txt": b"1", "d/open/b.txt": b"2"})
    locked = tmp_path / "d" / "locked"
    locked.chmod(0)
    out = tmp_path / "o.zip"
    try:
        assert cli.main([str(tmp_path / "d"), "-o", str(out), "--codepage", "gbk", "--no-config"]) == 1
    finally:
        locked.chmod(0o755)
    assert "locked" in capsys.readouterr().err
    assert not out.exists()


def test_links_that_cannot_be_stored_are_reported(tmp_path):
    tree(tmp_path, {"d/real/a.txt": b"1", "e.txt": b"2"})
    os.symlink("real", tmp_path / "d" / "folder-link")
    os.symlink("nowhere", tmp_path / "d" / "broken")
    os.symlink("../e.txt", tmp_path / "d" / "file-link.txt")
    result = make_zip([str(tmp_path / "d")], str(tmp_path / "o.zip"))
    assert result.warnings == [
        "d/folder-link: left out (link to a folder)",
        "d/broken: left out (broken link)",
    ]
    with zipfile.ZipFile(result.path) as zf:
        assert zf.read("d/file-link.txt") == b"2"


def test_selected_items_that_are_excluded_are_reported(tmp_path, capsys):
    tree(tmp_path, {"v.txt": b"1", ".env": b"2", "d/.hidden": b"3"})
    os.symlink("d", tmp_path / "link")
    items = [str(tmp_path / name) for name in ("v.txt", ".env", "link", "d")]
    assert cli.main([*items, "-o", str(tmp_path / "o.zip"), "--codepage", "gbk", "--no-config"]) == 0
    err = capsys.readouterr().err
    assert "warning: .env: left out (hidden; use --keep-hidden to keep it)" in err
    assert "warning: link: left out (link to a folder)" in err
    assert "d/.hidden" not in err  # inside a folder, leaving hidden files out is the documented default


def test_error_says_why_nothing_was_left_to_compress(tmp_path):
    tree(tmp_path, {"d/a.txt": b"1"})
    os.symlink("d", tmp_path / "link")
    with pytest.raises(ValueError, match=r"nothing to compress: link: left out \(link to a folder\)"):
        make_zip([str(tmp_path / "link")], str(tmp_path / "o.zip"))


def test_notification_mentions_what_was_left_out(tmp_path, monkeypatch):
    tree(tmp_path, {"d/a.txt": b"1"})
    os.symlink("nowhere", tmp_path / "d" / "broken")
    shown = []
    monkeypatch.setattr(cli, "notify", lambda title, text: shown.append(text))
    args = [str(tmp_path / "d"), "-o", str(tmp_path / "o.zip"), "--codepage", "gbk", "--no-config", "--notify"]
    assert cli.main(args) == 0
    assert shown[0].endswith("; 1 warning(s): d/broken: left out (broken link)")
