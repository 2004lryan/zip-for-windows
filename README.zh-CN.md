# zip-for-windows

在 Mac 上打出 Windows 能直接打开的压缩包：中文、日文、韩文文件名不乱码，也不夹带访达留下的
`__MACOSX`、`._*`、`.DS_Store`。

[English](https://github.com/2004lryan/zip-for-windows/blob/main/README.md)

## 为什么会乱码

访达的“压缩”把中文文件名按 UTF-8 写进去，却没有打 ZIP 的“UTF-8”标记。中文版 Windows 自带的解压、
不少国产解压软件按系统代码页（GBK）去读，文件名就成了 `鎶ュ憡.docx` 这样的乱码，有时还直接报错解不开。
压缩包里还夹着 `__MACOSX/` 和一堆 `._` 开头的文件，对方得手动删。

## zipwin 怎么做

- 文件名能用对方的代码页（简体中文是 GBK）写下的，就按代码页写，Windows 自带解压、WinRAR、360 压缩都按这个读；
  同时附一份 UTF-8 原名（Info-ZIP Unicode Path 扩展字段），7-Zip、bsdtar、The Unarchiver 读到的就是原名。
  Mac 自带的 `ditto` 不读这个字段，按 Mac 的系统语言猜编码：系统语言是中文的 Mac 解 GBK 包是对的，解 Shift-JIS 包就不对。
  对方用 Mac 时加 `--codepage utf-8`。
- 代码页里没有的字（表情符号、生僻字），这一条改用 UTF-8 并打上标准的 UTF-8 标记。
- 不收 `__MACOSX`、`._*`、`.DS_Store` 和隐藏文件。
- Windows 不许的字符（`\ : * ? " < > |`）换成全角，`CON`、`NUL` 这类保留名后面加 `_`，名字末尾的空格和句点去掉；
  同一文件夹里只差大小写的两个文件，第二个改成 `名字 (2).扩展名`。原文件都不动。

## 安装

```sh
pipx install zip-for-windows      # 或者 pip install zip-for-windows
```

只要 Python 3.9 以上，不依赖别的包。

## 用法

```sh
zipwin 资料                       # 生成同一文件夹下的“资料.zip”
zipwin a.pdf b.xlsx 照片/          # 多个项目生成“归档.zip”（系统语言是简体中文时）
zipwin 报告/ -o ~/Desktop/发给老师.zip
zipwin --check 收到的.zip          # 看看这个压缩包在 Windows 上会出什么问题
```

装成访达右键菜单：

```sh
zipwin --install-quick-action --title "压缩（Windows 兼容）"
```

之后在访达里选中文件，右键 → 快速操作 → 压缩（Windows 兼容）。压缩完成时发一条系统通知，出错时弹窗说明原因。
zipwin 只替换或删除它自己装的快速操作，同名的别的快速操作不动（加 `--force` 才会覆盖）。
卸载用 `zipwin --uninstall-quick-action --title "压缩（Windows 兼容）"`。

`--codepage` 默认看你 Mac 语言列表里第一个不是英语的语言（列表里没有再看 `LANG`）：简体中文 GBK、繁体中文 Big5、
日文 Shift-JIS、韩文 CP949，其他语言或只有英语时用 UTF-8。英语跳过不看，因为英文文件名放进哪个代码页都不出错，
所以系统语言是英语、第二语言是中文的 Mac 选的是 GBK。对方的 Windows 语言和你不一样时手动指定；
不知道对方用什么语言就用 `--codepage utf-8`。

指向文件的符号链接按原文件存进去；指向文件夹的链接、失效的链接、单独选中的隐藏文件不放进压缩包，每个都打印一条警告。
遇到没有读取权限的文件或文件夹就报错停下，不生成压缩包。

每次都要排除的文件，一行一个通配符写进 `~/.config/zip-for-windows/exclude`（`#` 开头是注释）。

## 许可证

MIT
