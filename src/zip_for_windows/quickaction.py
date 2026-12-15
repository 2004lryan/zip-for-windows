"""Install a Finder Quick Action ("right-click → Quick Actions → …") that runs zipwin."""

from __future__ import annotations

import os
import plistlib
import shlex
import shutil
import sys
from importlib import resources
from typing import Optional

DEFAULT_TITLE = "Compress for Windows"
MARKER = "ZipForWindowsQuickAction"  # key in Info.plist that marks a workflow this tool wrote


class NotOurs(Exception):
    """A Quick Action with the same title exists and was not created by zipwin."""


def services_dir() -> str:
    return os.path.expanduser("~/Library/Services")


def workflow_path(title: str, directory: Optional[str] = None) -> str:
    return os.path.join(directory or services_dir(), f"{title}.workflow")


def command_line(executable: Optional[str] = None) -> str:
    exe = executable or shutil.which("zipwin") or os.path.abspath(sys.argv[0])
    return f"{shlex.quote(exe)} --notify"


def is_ours(target: str) -> bool:
    try:
        with open(os.path.join(target, "Contents", "Info.plist"), "rb") as f:
            return bool(plistlib.load(f).get(MARKER))
    except (OSError, plistlib.InvalidFileException):
        return False


def install(
    title: str = DEFAULT_TITLE,
    directory: Optional[str] = None,
    executable: Optional[str] = None,
    force: bool = False,
) -> str:
    """Write the Quick Action bundle and return its path.

    An earlier zipwin Quick Action with the same title is replaced; any other workflow with that title
    is left alone unless ``force`` is set.
    """
    target = workflow_path(title, directory)
    contents = os.path.join(target, "Contents")
    if os.path.exists(target):
        if not (force or is_ours(target)):
            raise NotOurs(f"{target} exists and was not created by zipwin; choose another --title or pass --force")
        shutil.rmtree(target)
    os.makedirs(contents)
    template = resources.files("zip_for_windows").joinpath("resources/document.wflow").read_text("utf-8")
    command = command_line(executable)
    escaped = command.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    with open(os.path.join(contents, "document.wflow"), "w", encoding="utf-8") as f:
        f.write(template.replace("@COMMAND@", escaped))
    info = {
        MARKER: True,
        "NSServices": [
            {
                "NSBackgroundColorName": "background",
                "NSIconName": "NSActionTemplate",
                "NSMenuItem": {"default": title},
                "NSMessage": "runWorkflowAsService",
                "NSRequiredContext": {"NSApplicationIdentifier": "com.apple.finder"},
                "NSSendFileTypes": ["public.item"],
            }
        ]
    }
    with open(os.path.join(contents, "Info.plist"), "wb") as f:
        plistlib.dump(info, f)
    return target


def uninstall(title: str = DEFAULT_TITLE, directory: Optional[str] = None, force: bool = False) -> bool:
    target = workflow_path(title, directory)
    if not os.path.exists(target):
        return False
    if not (force or is_ours(target)):
        raise NotOurs(f"{target} was not created by zipwin; remove it in Finder or pass --force")
    shutil.rmtree(target)
    return True
