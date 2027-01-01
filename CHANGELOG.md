# Changelog

## 0.1.1 (2026-12-31)

- A folder that cannot be read now stops the run with an error (exit code 1); it used to be stored empty while zipwin reported success. The same goes for a link, inside a folder or selected directly, that points to a file or folder in a directory you have no permission to open: it used to be skipped with exit code 0 and now stops the run with a PermissionError.
- Warn about links to folders, broken links, special files and individually selected items that are left out, also in the Quick Action's notification.
- The Quick Action's notification also mentions the warning about paths near Windows' 260-character limit, which used to appear only in the terminal.
- When every selected item is left out, the error reads "nothing to compress:" followed by the reason for each item, instead of "every selected item was excluded; nothing to compress".

## 0.1.0 (2026-12-16)

- First release: `zipwin` command, Python API, `--check` for received archives, and a Finder Quick Action installer.
- Names are written in the recipient's code page (GBK, Big5, Shift-JIS or CP949, chosen from the macOS language by default) with an Info-ZIP Unicode Path field; names the code page cannot hold use UTF-8 with the UTF-8 flag.
- Leaves out macOS metadata and hidden files, makes names legal on Windows, normalizes NFD to NFC, and resolves names that differ only in case.
