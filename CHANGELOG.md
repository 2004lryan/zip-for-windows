# Changelog

## Unreleased

- A folder that cannot be read now stops the run with an error; it used to be stored empty while zipwin reported success.
- Warn about links to folders, broken links, special files and individually selected items that are left out, also in the Quick Action's notification.

## 0.1.0 (2026-12-16)

- First release: `zipwin` command, Python API, `--check` for received archives, and a Finder Quick Action installer.
- Names are written in the recipient's code page (GBK, Big5, Shift-JIS or CP949, chosen from the macOS language by default) with an Info-ZIP Unicode Path field; names the code page cannot hold use UTF-8 with the UTF-8 flag.
- Leaves out macOS metadata and hidden files, makes names legal on Windows, normalizes NFD to NFC, and resolves names that differ only in case.
