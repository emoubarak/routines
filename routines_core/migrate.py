"""`routines migrate`: rename data and task sheets written in the earlier format (names and JSON keys).

Dry run unless --apply. Before anything changes, every file that will change is copied to a backup folder with a
manifest; `routines migrate --restore <backup>` puts it back byte for byte. Restore refuses when drafts or pauses
changed since the migration (putting an old status back could publish something twice). A file that cannot be read is
left as it is and counted: every reader also accepts the earlier names.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import shutil
import sys
import tomllib
from datetime import datetime
from pathlib import Path

from . import compat

DRAFT_FILES = ("drafts.json", "drafts-before-limit.json", "brouillons.json", "brouillons-avant-limite.json")


def needed(data: Path) -> bool:
    return (data / "etat.json").exists() or any(p.is_file() for p in (data / "passages").glob("*/*/*"))


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _sha_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def new_name(rel: str) -> str:
    """The new relative path of a file of the data folder."""
    parts = rel.split("/")
    if len(parts) == 1:
        return compat.DATA_FILES.get(rel, rel)
    top = compat.FOLDERS.get(parts[0], parts[0])
    if top == "runs" and len(parts) >= 4:   # runs/<task>/<run>/<file or media folder>/...
        parts[3] = compat.RUN_FILES.get(parts[3], parts[3])
    elif top == "locks" and len(parts) == 2 and parts[1] == "modele-local.lock":
        parts[1] = "local-model.lock"
    return "/".join([top, *parts[1:]])


def _converter(new_rel: str, forward: bool):
    """The key mapping of a JSON file, or None when only its name changes."""
    parts = new_rel.split("/")
    run = compat.run if forward else compat.old_run
    draft = compat.draft if forward else compat.old_draft
    keys = compat.keys if forward else compat.old_keys
    each = lambda f: lambda d: [f(x) for x in d] if isinstance(d, list) else f(d)  # noqa: E731
    if new_rel == "state.json":
        return compat.state if forward else compat.old_state
    if new_rel == "telegram.json":
        return each(lambda x: keys(compat.MESSAGE, x))
    if parts[0] == "repairs" and new_rel.endswith(".json"):
        return lambda d: keys(compat.REPAIR, d)
    if parts[0] != "runs" or len(parts) != 4:
        return None
    if parts[3] == "run.json":
        return run
    if parts[3] in ("drafts.json", "drafts-before-limit.json"):
        return each(draft)
    if parts[3] == "report.json":
        if forward:
            return compat.report

        def back(d):
            if not isinstance(d, dict):
                return d
            if isinstance(d.get("claude_limit"), dict):
                d = {**d, "claude_limit": compat.old_keys(compat.LIMIT, d["claude_limit"])}
            return compat.old_keys(compat.REPORT, d)
        return back
    return None


def _convert(raw: bytes, converter) -> bytes:
    """Raises ValueError when the file is not readable JSON."""
    data = json.loads(raw.decode("utf-8"))
    new = converter(data)
    return raw if new == data else json.dumps(new, ensure_ascii=False, indent=1).encode()


def plan_data(data: Path) -> dict:
    """{"moves": [(old, new, new bytes or None)], "dirs": [...], "unreadable": [...], "conflicts": [...]}"""
    moves, unreadable, conflicts, dirs = [], [], [], []
    for folder, subfolders, files in os.walk(data):
        rel_folder = os.path.relpath(folder, data)
        links = [d for d in subfolders if os.path.islink(os.path.join(folder, d))]
        if rel_folder != "." and new_name(rel_folder + "/x").rsplit("/", 1)[0] != rel_folder:
            dirs.append(rel_folder)
        for name in sorted(files + links):
            rel = name if rel_folder == "." else f"{rel_folder}/{name}"
            path = data / rel
            new = new_name(rel)
            content = None
            converter = _converter(new, True)
            if converter and not path.is_symlink():
                raw = path.read_bytes()
                try:
                    content = _convert(raw, converter)
                    content = None if content == raw else content
                except ValueError:
                    unreadable.append(rel)
                    if rel.startswith("passages/"):
                        new = "runs/" + rel.split("/", 1)[1]   # keeps its name, readers accept it
                    else:
                        new = rel
            if new == rel and content is None:
                continue
            if new != rel and os.path.lexists(data / new):
                conflicts.append(f"{rel}: {new} already exists")
                continue
            moves.append((rel, new, content))
    return {"moves": moves, "dirs": sorted(dirs), "unreadable": unreadable, "conflicts": conflicts}


# ---- task sheets ----------------------------------------------------------------------------------------------------

KEY_LINE = re.compile(r"^(\s*)([A-Za-z0-9_-]+)(\s*=)")


def convert_sheet(text: str) -> str:
    """Rename the top level keys; comments, values and layout stay. Raises ValueError if the result would differ."""
    out, inside, table = [], "", False
    for line in text.splitlines(keepends=True):
        m = None if inside or table else KEY_LINE.match(line)
        if m and m.group(2) in compat.SHEET:
            line = m.group(1) + compat.SHEET[m.group(2)] + m.group(3) + line[m.end():]
        rest = line
        while rest:
            if inside:
                i = rest.find(inside)
                if i < 0:
                    break
                rest, inside = rest[i + 3:], ""
                continue
            if rest.lstrip().startswith("#"):
                break
            found = re.search(r'"""|\'\'\'|"(?:\\.|[^"\\])*"|\'[^\']*\'|#', rest)
            if not found or found.group(0) == "#":
                break
            if found.group(0) in ('"""', "'''"):
                inside = found.group(0)
            rest = rest[found.end():]
        if not inside and line.lstrip().startswith("["):
            table = True
        out.append(line)
    new = "".join(out)
    if tomllib.loads(new) != compat.keys(compat.SHEET, tomllib.loads(text)):
        raise ValueError("the rewritten sheet would not mean the same")
    return new


def plan_sheets(tasks: Path) -> dict:
    changes, unreadable = [], []
    for p in sorted(tasks.glob("*.toml")) if tasks.is_dir() else []:
        with open(p, encoding="utf-8", newline="") as f:
            text = f.read()
        try:
            new = convert_sheet(text)
        except (ValueError, tomllib.TOMLDecodeError) as exc:
            unreadable.append(f"{p.name}: {exc}")
            continue
        if new != text:
            changes.append((p, new.encode()))
    return {"changes": changes, "unreadable": unreadable}


# ---- apply and restore ----------------------------------------------------------------------------------------------

def _take_locks(data: Path) -> list[int]:
    """Holds every task lock of both formats: refuses while a run is going."""
    held, busy = [], []
    for p in sorted([*(data / "verrous").glob("*.lock"), *(data / "locks").glob("*.lock"),
                     data / "etat.lock", data / "state.lock"]):
        if not p.exists():
            continue
        fd = os.open(p, os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            held.append(fd)
        except BlockingIOError:
            os.close(fd)
            busy.append(p.stem)
    if busy:
        for fd in held:
            os.close(fd)
        raise RuntimeError(f"running now: {', '.join(busy)}. Try again when they are done")
    return held


def _write(path: Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".migrating")
    tmp.write_bytes(raw)
    if path.exists():
        shutil.copymode(path, tmp)
    os.replace(tmp, path)


def _keep(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target, follow_symlinks=False)


def apply(data: Path | None, tasks: Path | None, backup: Path) -> dict:
    held = _take_locks(data) if data and data.is_dir() else []
    try:
        dp = plan_data(data) if data and data.is_dir() else {"moves": [], "dirs": [], "unreadable": [], "conflicts": []}
        sp = plan_sheets(tasks) if tasks else {"changes": [], "unreadable": []}
        if dp["conflicts"]:
            raise RuntimeError("both formats present:\n  " + "\n  ".join(dp["conflicts"][:20]))
        if sp["unreadable"]:
            raise RuntimeError("unreadable task sheets:\n  " + "\n  ".join(sp["unreadable"]))
        backup.mkdir(parents=True, exist_ok=False)
        manifest = {"data": str(data) if data else "", "files": [], "dirs": dp["dirs"], "sheets": []}
        for old, new, content in dp["moves"]:
            source = data / old
            if source.is_symlink() or content is None and not _converter(new, True):
                manifest["files"].append({"old": old, "new": new, "old_sha": "", "new_sha": ""})   # renamed only
                continue
            _keep(source, backup / "data" / old)
            sha = _sha_file(source)
            manifest["files"].append({"old": old, "new": new, "old_sha": sha,
                                      "new_sha": sha if content is None else _sha(content)})
        for path, content in sp["changes"]:
            _keep(path, backup / "sheets" / path.name)
            manifest["sheets"].append({"path": str(path), "old_sha": _sha_file(path), "new_sha": _sha(content)})
        # written before the first change: an interrupted migration can be restored
        (backup / "manifest.json").write_text(json.dumps(manifest, indent=1))
        for old, new, content in dp["moves"]:
            source, target = data / old, data / new
            target.parent.mkdir(parents=True, exist_ok=True)
            if content is None:
                os.replace(source, target)
            else:
                _write(source, content)
                os.replace(source, target)
        for rel in sorted(dp["dirs"], key=len, reverse=True):
            (data / new_name(rel + "/x")).parent.mkdir(parents=True, exist_ok=True)
            try:
                (data / rel).rmdir()
            except OSError:
                pass
        for path, content in sp["changes"]:
            _write(path, content)
        return {"files": len(dp["moves"]), "sheets": len(sp["changes"]), "unreadable": dp["unreadable"]}
    finally:
        for fd in held:
            os.close(fd)


def _old_name(rel: str) -> str:
    """For a file written after the migration."""
    parts = rel.split("/")
    folders = {new: old for old, new in compat.FOLDERS.items()}
    if len(parts) == 1:
        return {new: old for old, new in compat.DATA_FILES.items()}.get(rel, rel)
    top = folders.get(parts[0], parts[0])
    if parts[0] == "runs" and len(parts) >= 4:
        parts[3] = compat.OLD_RUN_FILE.get(parts[3], parts[3])
    elif parts[0] == "locks" and parts[1:] == ["local-model.lock"]:
        parts[1] = "modele-local.lock"
    return "/".join([top, *parts[1:]])


def restore(backup: Path, keep_current: bool = False) -> dict:
    """With keep_current, drafts and pauses changed since the migration are not a refusal: the current content of those
    files is written back under the earlier names and keys, so nothing done since is lost. This is the rollback of an
    installation that has been used since its migration."""
    manifest = json.loads((backup / "manifest.json").read_text())
    data = Path(manifest["data"]) if manifest["data"] else None
    held = _take_locks(data) if data and data.is_dir() else []
    try:
        refused, changed, added = [], [], []
        known = {f["new"] for f in manifest["files"]} | {f["old"] for f in manifest["files"]}
        for f in manifest["files"]:
            if not f["new_sha"]:
                continue
            new, old = data / f["new"], data / f["old"]
            if new.exists() and _sha_file(new) == f["new_sha"]:
                continue
            if old.exists() and _sha_file(old) == f["old_sha"]:
                continue   # never migrated (interrupted)
            is_draft = new.name in DRAFT_FILES or f["new"] == "state.json"
            (refused if is_draft or not new.exists() else changed).append(f["new"])
        if data:
            for top in ("runs", "locks", "requests", "repairs"):
                for p in (data / top).rglob("*"):
                    rel = p.relative_to(data).as_posix()
                    if p.is_dir() or rel in known:
                        continue
                    (refused if p.name in DRAFT_FILES else added).append(rel)
            if (data / "state.json").exists() and "state.json" not in known:
                refused.append("state.json")
        for s in manifest["sheets"]:
            if _sha_file(Path(s["path"])) not in (s["new_sha"], s["old_sha"]):
                refused.append(s["path"])
        if keep_current:
            changed += [r for r in refused if data and (data / r).is_file()]
            added += [r for r in ["state.json"] if r in refused and r not in known]
            refused = [r for r in refused if not (data and (data / r).is_file())
                       and not (data and r in known) and r != "state.json"]
        if refused:
            raise RuntimeError("changed since the migration (drafts, pauses or task sheets), nothing restored:\n  "
                               + "\n  ".join(sorted(refused)[:40]))
        for f in manifest["files"]:
            new, old = data / f["new"], data / f["old"]
            if f["new"] != f["old"] and not os.path.lexists(new):
                continue
            old.parent.mkdir(parents=True, exist_ok=True)
            if f["new_sha"] and f["new"] in changed:
                _write_back(new, old, f["new"])
                continue
            if new != old:
                os.replace(new, old)
            if f["old_sha"] and _sha_file(old) != f["old_sha"]:
                shutil.copy2(backup / "data" / f["old"], old)
        for rel in added:   # written since: same content, earlier names
            _write_back(data / rel, data / _old_name(rel), rel)
        for rel in manifest["dirs"]:
            (data / rel).mkdir(parents=True, exist_ok=True)
        if data:
            made = {new_name(rel + "/x").rsplit("/", 1)[0] for rel in manifest["dirs"]}
            for rel in sorted(made, key=len, reverse=True):
                try:
                    (data / rel).rmdir()
                except OSError:
                    pass
        for s in manifest["sheets"]:
            shutil.copy2(backup / "sheets" / Path(s["path"]).name, s["path"])
        return {"files": len(manifest["files"]), "sheets": len(manifest["sheets"]), "rewritten": changed + added}
    finally:
        for fd in held:
            os.close(fd)


def _write_back(source: Path, target: Path, new_rel: str) -> None:
    converter = _converter(new_rel, False)
    if converter:
        try:
            _write(source, _convert(source.read_bytes(), converter))
        except ValueError:
            pass
    target.parent.mkdir(parents=True, exist_ok=True)
    os.replace(source, target)


def command(a) -> int:
    from . import core
    data = None if a.sheets_only else core.DATA
    tasks = None if a.data_only else core.TASKS
    try:
        if a.restore:
            r = restore(Path(a.restore).expanduser(), a.keep_current)
            print(f"restored: {r['files']} data file(s), {r['sheets']} task sheet(s)"
                  + (f"; {len(r['rewritten'])} file(s) written since were renamed back" if r["rewritten"] else ""))
            return 0
        if not a.apply:
            dp = plan_data(data) if data and data.is_dir() else {"moves": [], "unreadable": [], "conflicts": []}
            sp = plan_sheets(tasks) if tasks else {"changes": [], "unreadable": []}
            print(f"data {data or '-'}: {len(dp['moves'])} file(s) to rename or rewrite, "
                  f"{sum(c is not None for _, _, c in dp['moves'])} with new keys")
            print(f"task sheets {tasks or '-'}: {len(sp['changes'])} to rewrite")
            for line in dp["conflicts"][:20]:
                print(f"conflict: {line}")
            for line in dp["unreadable"] + sp["unreadable"]:
                print(f"unreadable, left as is: {line}")
            print("Dry run: nothing changed. Run `routines migrate --apply`.")
            return 1 if dp["conflicts"] or sp["unreadable"] else 0
        root = data or tasks
        backup = root.parent / f"{root.name}-backup-{datetime.now():%Y%m%d-%H%M%S}"
        if not data:   # sheets live in a repository: keep the backup out of it
            backup = core.DATA / f"sheets-backup-{datetime.now():%Y%m%d-%H%M%S}"
        r = apply(data, tasks, backup)
        print(f"migrated: {r['files']} data file(s), {r['sheets']} task sheet(s); backup: {backup}")
        for line in r["unreadable"]:
            print(f"unreadable, left as is: {line}")
        print(f"Undo: routines migrate --restore {backup}")
        return 0
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"routines migrate: {exc}", file=sys.stderr)
        return 1
