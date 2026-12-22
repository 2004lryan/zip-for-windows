# zip-for-windows

Create ZIP archives on a Mac that open cleanly on Windows: file names in Chinese, Japanese or
Korean stay readable, and Finder's `__MACOSX`, `._*` and `.DS_Store` clutter is left out.

[中文说明](https://github.com/2004lryan/zip-for-windows/blob/main/README.zh-CN.md)

## The problem

Finder's **Compress** writes non-ASCII file names as UTF-8 but does not set the ZIP "UTF-8" flag.
Windows tools that fall back to the system code page (GBK on Chinese Windows, Shift-JIS on
Japanese Windows, …) then show every such name as mojibake, and some refuse to extract it:

```
报告.docx      →  鎶ュ憡.docx           (Chinese Windows)
議事録.docx    →  隴ｰ莠矩鹸.docx         (Japanese Windows)
```

The archive also carries `__MACOSX/` and `._` resource-fork files the recipient has to delete.

## What zipwin does

| | Finder "Compress" | `zipwin` |
|---|---|---|
| Name that fits the recipient's code page (`报告.docx`) | UTF-8 bytes, no flag | code-page bytes, plus the UTF-8 original in an Info-ZIP Unicode Path field (0x7075) |
| Name the code page cannot hold (`🎉.txt`) | UTF-8 bytes, no flag | UTF-8 bytes **with** the UTF-8 flag |
| `__MACOSX/`, `._*`, `.DS_Store`, hidden files | included | left out |
| `a:b.txt`, `CON.txt`, trailing dots or spaces | kept (Windows cannot create them) | renamed to legal Windows names |
| Decomposed (NFD) names such as Korean or accented Latin | kept | normalized to NFC |
| `A.txt` and `a.txt` in one folder | both kept (one overwrites the other on Windows) | the later one in name order is stored as `a (2).txt` |

Tools that read the Unicode Path field (7-Zip, bsdtar/libarchive, The Unarchiver) get the exact
original name; tools that only know the system code page get a correct name too, because it is
written in that code page. macOS's own `ditto` ignores the field and guesses the encoding from the
Mac's language: a `gbk` archive opens correctly on a Mac set to Chinese, a `shift_jis` one does not.
For recipients on a Mac, use `--codepage utf-8`.

## Install

```sh
pipx install zip-for-windows      # or: pip install zip-for-windows
```

Requires Python 3.9 or newer and nothing else. It also runs on Linux.

## Use

```sh
zipwin 资料                       # → 资料.zip next to the folder
zipwin a.pdf b.xlsx photos/       # several items → Archive.zip (归档.zip when macOS is in Simplified Chinese)
zipwin report/ -o ~/Desktop/report-for-windows.zip
zipwin --check received.zip       # list what would go wrong when it is opened on Windows (exit 1 if anything)
```

### Finder Quick Action

```sh
zipwin --install-quick-action
```

Then right-click files in Finder → **Quick Actions → Compress for Windows**. A notification
confirms each archive; a failure opens an alert with the reason. Remove it with
`zipwin --uninstall-quick-action`; pass `--title "…"` to use another menu title. zipwin only
replaces or removes Quick Actions it created itself (`--force` overrides that).

### Options

| Option | Meaning |
|---|---|
| `--codepage auto` | Code page of the recipient's Windows. `auto` (default) takes the first language other than English in your macOS language list (then `LANG`): Simplified Chinese → `gbk`, Traditional Chinese → `big5`, Japanese → `shift_jis`, Korean → `cp949`, any other language, or English only → `utf-8`. English is skipped because English names fit every code page, so a Mac set to English with Chinese second picks `gbk`. Set it explicitly when the recipient's Windows language differs. |
| `--replace auto\|fullwidth\|underscore` | How to replace `\ : * ? " < > \|`. `auto` uses full-width look-alikes (`：`) for CJK code pages and `_` otherwise. |
| `--keep-hidden` | Keep files and folders whose names start with `.` (left out by default). |
| `--exclude GLOB` | Leave out names matching `GLOB`; repeatable. |
| `-o PATH` | Where to write the archive; an existing file is replaced only with `--force`. Without `-o`, zipwin uses Finder's naming and never overwrites (`name 2.zip`, `name 3.zip`, …). |
| `-q` | Print only the archive path. |

Patterns you always want excluded can go in `~/.config/zip-for-windows/exclude`, one glob per
line (`#` starts a comment); `--no-config` ignores the file.

### Python API

```python
from zip_for_windows import Options, make_zip, check_archive

result = make_zip(["资料"], "资料.zip", Options(codepage="gbk"))
print(result.path, result.files, result.renamed)
print(check_archive("received.zip"))
```

## Limits

- The legacy code page must match the recipient's Windows display language. An archive written
  as GBK shows mojibake in tools that ignore the Unicode Path field on, say, Japanese Windows;
  use `--codepage utf-8` when you do not know the recipient.
- Encryption, split archives and preserving Unix permissions or extended attributes are out of
  scope: the archive is meant to be opened on Windows.
- Symbolic links to files are stored as the file they point to. Links to folders and broken links
  are left out, and so is a hidden file you select by name; zipwin prints a warning for each.
- A file or folder you have no permission to read stops the run with an error, and no archive is
  written.

## Development

```sh
python -m pip install pytest
python -m pytest
```

Bug reports and pull requests are welcome, especially reports of archives that a particular
Windows tool still shows wrongly (please name the tool, its version and the Windows language).

## License

MIT
