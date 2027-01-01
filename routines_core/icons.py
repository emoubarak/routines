"""The logo of the project a task or timer belongs to, taken from the project's own repository."""
from __future__ import annotations

import re
from pathlib import Path

from . import core

FOLDERS = ("", "public", "web", "static", "app", "board", "dashboard", "page", "site", "docs")
FILES = ("favicon.svg", "icon.svg", "icons/icon-192.png", "apple-touch-icon.png", "icon-192.png", "favicon.png", "favicon.ico")


def project_of(*texts: str) -> str:
    """owner/name of the first path under the projects folder found in a command or a folder, or ''."""
    root = re.escape(str(core.PROJECTS))
    for text in texts:
        m = re.search(rf"(?:{root}|~/{re.escape(core.PROJECTS.name)})/([\w.-]+/[\w.-]+)", text or "")
        if m and (core.PROJECTS / m[1]).is_dir():
            return m[1]
    return ""


def find(project: str) -> Path | None:
    """The icon file of owner/name; a side repository (app-docs) borrows the main one's (app)."""
    if not re.fullmatch(r"[\w-][\w.-]*/[\w-][\w.-]*", project or ""):
        return None
    names = [project]
    owner, name = project.split("/")
    while "-" in name:
        name = name.rsplit("-", 1)[0]
        names.append(f"{owner}/{name}")
    for candidate in names:
        for folder in FOLDERS:
            for file in FILES:
                f = core.PROJECTS / candidate / folder / file
                if f.is_file() and f.resolve().is_relative_to(core.PROJECTS.resolve()):
                    return f
    return None
