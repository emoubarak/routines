#!/usr/bin/env python3
"""Server of the Routines page (standard library only).

    routines serve                     # http://127.0.0.1:8410 (HOST and PORT, or host and port in the config)

Read: /api/state (tasks, other schedules of the machine, runs, drafts; ?fresh=1 reads the inventory again),
/api/task?id=, /api/run?task=&run=, /api/engines, /api/log?unit=, /api/when?q=, /api/media?task=&run=&f=.
Write (header X-Routines: 1, JSON): /api/launch, /api/pause, /api/alert (hide a failure), /api/draft,
/api/sentence, /api/create, /api/settings, /api/hermes/pause.
The earlier addresses (/api/etat, /api/lancer...) answer in their earlier shape, for programs and pages still open.
The browser only sends ids, known actions and the allowed fields of a task sheet (PAGE_FIELDS): never a path, a command
or a script (those are added through a sheet in the repository). There is no login: see the README.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import chains, compat, config, core, engines, hermes, icons, sentence

WEB = Path(__file__).resolve().parent.parent / "web"
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
         ".webp": "image/webp", ".gif": "image/gif", ".mp4": "video/mp4", ".webm": "video/webm", ".pdf": "application/pdf", ".webmanifest": "application/manifest+json"}
STATIC = {"/": "index.html", "/app.js": "app.js", "/theme.js": "theme.js", "/style.css": "style.css",
            "/sw.js": "sw.js", "/manifest.webmanifest": "manifest.webmanifest", "/favicon.svg": "favicon.svg",
            "/fonts/Geist.woff2": "fonts/Geist.woff2", "/fonts/GeistMono.woff2": "fonts/GeistMono.woff2",
            "/fonts/Inter.woff2": "fonts/Inter.woff2", "/vendor/marked.min.js": "vendor/marked.min.js"}
STATIC.update({f"/icons/{n}": f"icons/{n}" for n in ("icon-192.png", "icon-512.png", "maskable-192.png",
                                                        "maskable-512.png", "apple-touch-icon.png")})
INVENTORY_TTL = 60
_inv = {"t": 0.0, "d": None}
_inv_busy = threading.Lock()
# the page only runs its own scripts: a booby-trapped link or HTML in a result cannot call anything
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; media-src 'self'; connect-src 'self'; "
       "font-src 'self'; frame-ancestors 'self' " + os.environ.get("ROUTINES_FRAME", "") + "; base-uri 'none'; form-action 'self'")
PAGE_FIELDS = {"name", "description", "when", "engine", "instructions", "project", "profile", "sites", "output", "notify", "time_limit"}
def allowed_hosts() -> set[str]:
    port = os.environ.get("PORT", "8410")
    h = {f"{os.environ.get('HOST', '127.0.0.1')}:{port}", f"127.0.0.1:{port}", f"localhost:{port}"}
    return h | {x.strip().lower() for x in os.environ.get("ROUTINES_ALLOWED_HOSTS", "").split(",") if x.strip()}


def inventory(fresh: bool = False) -> dict:
    """The last inventory; one scan at a time, other requests get the previous one without waiting.
    A failed scan keeps the previous one (one unreadable timer does not take the page down)."""
    if not fresh and _inv["d"] and time.time() - _inv["t"] <= INVENTORY_TTL:
        return _inv["d"]
    if not _inv_busy.acquire(blocking=_inv["d"] is None):
        return _inv["d"]
    try:
        _inv["d"], _inv["t"] = core.inventory(), time.time()
    except Exception:
        traceback.print_exc()
        if _inv["d"] is None:
            _inv["d"] = {"timers": [], "crontab": [], "agents": [], "hermes": [], "read_at": 0}
        _inv["t"] = time.time()
    finally:
        _inv_busy.release()
    return _inv["d"]


def _refresh_loop() -> None:
    while True:
        try:
            inventory(fresh=True)
        except Exception:
            traceback.print_exc()
        try:
            core.sweep_telegram()   # handled messages (drafts approved, failure settled) leave the chat
        except Exception:
            traceback.print_exc()
        time.sleep(INVENTORY_TTL)


def _links() -> list[dict]:
    """Links to your other tools, shown on the Settings page (ROUTINES_LINKS: {"links": [{name, detail, url}]})."""
    return [compat.keys(compat.LINK, x) for x in config.json_file("ROUTINES_LINKS").get("links", []) if str(x.get("url", "")).startswith("http")]


_git_lock = threading.Lock()


def git_push(message: str, path: Path) -> None:
    """ROUTINES_GIT_PUSH=1: a sheet created from the page is committed and pushed, in the repository that holds it."""
    if os.environ.get("ROUTINES_GIT_PUSH") != "1":
        return

    def work():
        with _git_lock:
            try:
                git = lambda *a, t=30: subprocess.run(["git", *a], cwd=path.parent, capture_output=True, text=True, timeout=t)
                git("add", "--", path.name)
                if git("commit", "-q", "-m", message, "--", path.name).returncode == 0 and git("remote").stdout.strip():
                    git("push", "-q", "origin", "HEAD", t=60)
            except Exception:
                traceback.print_exc()
    threading.Thread(target=work, daemon=True).start()


def overview(fresh: bool = False) -> dict:
    inv = inventory(fresh)
    task_list = core.task_views(inv["timers"])
    for t in task_list:
        command = t.get("command") or []
        t["logo_project"] = t.get("project") or icons.project_of(" ".join(map(str, command)) if isinstance(command, list) else str(command))
    timers = [{**m, "project": icons.project_of(m.get("command", ""), m.get("directory", ""))} for m in inv["timers"] if not m["ours"]]
    used = {t["logo_project"] for t in task_list} | {m["project"] for m in timers}
    week = time.time() - 7 * 86400
    # the latest 300 runs for the lists, PLUS every run of the last 7 days (the failures of a slow task stay visible
    # when another task runs often)
    view = {}
    for j in core.runs(limit=300) + core.runs_since(week):
        view[(j.get("task"), j.get("run"))] = {k: v for k, v in j.items() if k not in ("result", "log")}
    runs_list = sorted(core.settle_alerts(list(view.values())), key=lambda j: j.get("started", 0), reverse=True)
    # a pause set after a failure, not by the script: the task is stopped on purpose, shown as one line without badge.
    # A script that pauses itself waits for a decision: it stays in "Needs you"
    pauses = core.read_state().get("pauses", {})
    for j in runs_list:
        p = pauses.get(j.get("task"))
        if j.get("status") in core.FAILURES and not j.get("settled") and p and p.get("by") != "script" and p.get("since", 0) > j.get("started", 0):
            j["settled"] = "pause"
    drafts = core.all_drafts()
    elsewhere = 0
    for b in drafts:
        if b["status"] == "a_valider" and core.reviewed_elsewhere(b.get("task", "")):
            b["elsewhere"] = True
            elsewhere += 1
    # the page gets the latest 300, plus the failures of the last 7 days and what is running (not thousands of successes)
    sending = [j for i, j in enumerate(runs_list) if i < 300 or j["status"] == "en_cours"
             or (j["status"] in core.FAILURES and j.get("started", 0) > week)]
    return {"now": time.time(), "tasks": task_list, "runs": sending, "drafts": drafts,
            "icons": sorted(p for p in used if p and icons.find(p)),
            "others": {"timers": timers, "crontab": inv["crontab"],
                       "agents": inv["agents"], "hermes": inv.get("hermes", [])},
            "inventory_read": inv["read_at"], "links": _links(),
            "kinds": dict(core.TRANSLATIONS.get("kinds") or core.TRANSLATIONS.get("natures", [])), "telegram": core._telegram() is not None,
            "subscription_engines": sorted(k for k, e in engines.entries().items() if e.get("subscription")),
            "review_elsewhere": {"name": core.REVIEW_NAME, "url": core.REVIEW_URL, "count": elsewhere},
            "counters": {"to_review": sum(b["status"] == "a_valider" and not b.get("elsewhere") for b in drafts),
                          "running": sum(j["status"] == "en_cours" for j in runs_list),
                          "failures7": sum(j["status"] in core.FAILURES and j.get("started", 0) > week for j in runs_list),
                          "alerts": sum(j["status"] in core.FAILURES and j.get("started", 0) > week and not j.get("settled")
                                         for j in runs_list)}}


def task_detail(ident: str) -> dict:
    t = core.sheet(ident)
    try:
        next_runs = core.when(t["when"], 5)["next_runs"] if t.get("when") else []
    except core.Refused:
        next_runs = []
    return {"sheet": dict(t), "problems": core.check_sheet(t), "next_runs": next_runs,
            "runs": core.settle_alerts(core.runs(t["id"], 100)), "paused": t["id"] in core.read_state().get("pauses", {})}


def unit_log(unit: str) -> str:
    known_units = {m["unit"]: m["service"] for m in inventory()["timers"]}
    if unit not in known_units:
        raise core.Refused("unknown unit")
    p = subprocess.run(["journalctl", "--user", "-u", known_units[unit], "-n", "300", "--no-pager", "-o", "short-iso"],
                       capture_output=True, text=True, timeout=20)
    return p.stdout[-60000:] or "The log is empty."


def _headless_repairs(limit=30):
    folder = Path.home() / ".local/share/routines/repairs"
    if not folder.is_dir():
        return []
    logs = sorted(folder.glob("*.log"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]
    out = []
    for p in logs:
        jid = p.stem
        pid_file = folder / f"{jid}.pid"
        running = False
        if pid_file.is_file():
            try:
                pid = int(pid_file.read_text().strip())
                os.kill(pid, 0)
                running = True
            except (ValueError, OSError):
                pass
        try:
            text = p.read_text(errors="replace")
            st = p.stat()
        except OSError:
            continue
        first = next((l.strip() for l in text.splitlines() if l.strip()), jid)
        out.append({"id": jid, "title": first[:140], "mtime": int(st.st_mtime),
                    "size": st.st_size, "running": running, "tail": text[-3000:]})
    return out


class Page(BaseHTTPRequestHandler):
    server_version = "routines"

    def log_message(self, fmt, *args):
        if os.environ.get("ROUTINES_LOG"):
            super().log_message(fmt, *args)

    def _send(self, code: int, corps: bytes, type_: str, cache: str = "no-store") -> None:
        try:
            self.send_response(code)
            self.send_header("Content-Type", type_)
            self.send_header("Content-Length", str(len(corps)))
            self.send_header("Cache-Control", cache)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            if type_.startswith("text/html"):
                self.send_header("Content-Security-Policy", CSP)
            self.end_headers()
            self.wfile.write(corps)
        except (BrokenPipeError, ConnectionResetError):   # page closed or reloaded before the answer: nothing to report
            self.close_connection = True

    def _media(self, f: Path) -> None:
        """A draft's media file, with Range support (a video plays and seeks on a phone)."""
        size, start, end, code = f.stat().st_size, 0, f.stat().st_size - 1, 200
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", (self.headers.get("Range") or "").strip())
        if m and (m[1] or m[2]):
            start = int(m[1]) if m[1] else max(0, size - int(m[2]))
            end = min(int(m[2]), size - 1) if m[1] and m[2] else size - 1
            code = 206 if start <= end else 416
        try:
            self.send_response(code)
            self.send_header("Content-Type", TYPES[f.suffix.lower()])
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "private, max-age=3600")
            if code == 416:
                self.send_header("Content-Range", f"bytes */{size}")
            elif code == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            rest = 0 if code == 416 else end - start + 1
            self.send_header("Content-Length", str(rest))
            self.end_headers()
            with f.open("rb") as h:
                h.seek(start)
                while rest > 0 and (block := h.read(min(rest, 1 << 18))):
                    self.wfile.write(block)
                    rest -= len(block)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def _json(self, d, code: int = 200) -> None:
        self._send(code, json.dumps(d, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _host_ok(self) -> bool:
        if (self.headers.get("Host") or "").lower() not in allowed_hosts():
            self._json({"error": "address not allowed"}, 421)
            return False
        return True

    def do_GET(self):
        if not self._host_ok():
            return
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path in STATIC:
                f = WEB / STATIC[u.path]
                cache = "no-cache" if f.suffix in (".html", ".js", ".css", ".webmanifest") else "max-age=86400"
                body = f.read_bytes()
                if u.path == "/theme.js":
                    body = f"const HUB = {json.dumps(os.environ.get('ROUTINES_FRAME', ''))};\n".encode() + body
                return self._send(200, body, TYPES.get(f.suffix, "application/octet-stream"), cache)
            if u.path == "/api/icon":
                f = icons.find(q.get("project", ""))
                if not f:
                    return self._error("no icon", 404)
                return self._send(200, f.read_bytes(), TYPES.get(f.suffix, "image/x-icon"), "max-age=86400")
            if u.path == "/api/media":
                return self._media(core.media_file(q.get("task", q.get("tache", "")), q.get("run", q.get("p", "")), q.get("f", "")))
            if u.path == "/api/state":
                return self._json(overview(q.get("fresh") == "1"))
            if u.path == "/api/run":
                return self._json(core.run(q.get("task", ""), q.get("run", "")))
            if u.path == "/api/task":
                return self._json(task_detail(q.get("id", "")))
            if u.path == "/api/engines":
                return self._json({"engines": engines.engine_choices(), "settings": engines.load_settings(),
                                   "projects": sentence.project_list(), "profiles": sentence.agent_profiles(), "chains": chains.page()})
            if u.path == "/api/log":
                return self._json({"log": unit_log(q.get("unit", q.get("unite", "")))})
            if u.path == "/api/repairs":
                return self._json({"repairs": _headless_repairs()})
            if u.path in ("/api/when", "/api/quand"):
                r = core.when(q.get("q", ""), 3)
                return self._json(r if u.path == "/api/when" else
                                  {"normal": r["normal"], "prochains": r["next_runs"], "texte": r["text"]})
            # ---- earlier addresses, earlier shapes
            if u.path == "/api/etat":
                return self._json(compat.old_overview(overview(q.get("frais") == "1")))
            if u.path == "/api/passage":
                return self._json(compat.old_run(core.run(q.get("tache", ""), q.get("p", ""))))
            if u.path == "/api/tache":
                d = task_detail(q.get("id", ""))
                return self._json({"fiche": compat.old_keys(compat.SHEET, d["sheet"]), "problemes": d["problems"],
                                   "prochains": d["next_runs"], "passages": [compat.old_run(x) for x in d["runs"]],
                                   "pause": d["paused"]})
            if u.path == "/api/moteurs":
                return self._json({"moteurs": [{"cle": m["key"], "libelle": m["label"], "famille": m["family"],
                                                **({"charge": m["loaded"]} if "loaded" in m else {})}
                                               for m in engines.engine_choices()],
                                   "reglages": compat.old_keys(compat.SETTINGS, engines.load_settings()),
                                   "projets": sentence.project_list(), "profils": sentence.agent_profiles()})
            if u.path == "/api/journal":
                return self._json({"journal": unit_log(q.get("unite", ""))})
            return self._error("unknown page", 404)
        except core.Refused as exc:
            return self._error(str(exc), 400)
        except Exception as exc:
            traceback.print_exc()
            return self._error(f"server error: {exc}", 500)

    def _error(self, text: str, code: int) -> None:
        self._json({"error": text, "erreur": text}, code)

    def do_POST(self):
        if not self._host_ok():
            return
        if self.headers.get("X-Routines") != "1":
            return self._error("missing X-Routines header", 403)
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if not 0 <= n <= 200_000:
                return self._error("request size not allowed", 400)
            d = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(d, dict):
                raise ValueError
        except ValueError:
            return self._error("unreadable JSON", 400)
        u = urlparse(self.path).path
        old = u in OLD_POSTS
        u = OLD_POSTS.get(u, u)
        task, stamp = str(d.get("tache" if old else "task", "")), str(d.get("passage" if old else "run", ""))
        try:
            if u == "/api/launch":
                core.request_run(str(d.get("id", "")))
                return self._json({"ok": True})
            if u == "/api/pause":
                core.set_paused(str(d.get("id", "")), bool(d.get("pause" if "pause" in d else "paused")), by="page")
                inventory(fresh=True)
                return self._json({"ok": True})
            if u == "/api/alert":
                core.hide_alert(task, stamp, d.get("masquer" if old else "hide", True) is not False)
                return self._json({"ok": True})
            if u == "/api/draft":
                b = core.change_draft(task, stamp, str(d.get("id", "")), str(d.get("action", "")),
                                      d.get("texte" if old else "text"))
                return self._json({"ok": True, "brouillon": compat.old_draft(b)} if old else {"ok": True, "draft": b})
            if u == "/api/sentence":
                r = sentence.understand(str(d.get("phrase" if old else "sentence", "")),
                                        d.get("moteur" if old else "engine") or None)
                if old:
                    r = compat.old_keys(compat.SENTENCE, r)
                    r["fiche"] = compat.old_keys(compat.SHEET, r["fiche"])
                return self._json(r)
            if u == "/api/create":
                sent = d.get("fiche" if old else "sheet")
                sent = compat.keys(compat.SHEET, sent) if isinstance(sent, dict) else {}
                extra = sorted(set(sent) - PAGE_FIELDS)
                if extra:
                    raise core.Refused(f"field not allowed from the page: {', '.join(extra)} (a command or a folder is added through a task file in the repository)")
                f = dict(sent)
                if "engine" in f:
                    f["engine"] = core.ALIASES.get(f["engine"], f["engine"])
                if f.get("engine") == "script":
                    raise core.Refused("a \u201cscript\u201d task is added through a task file in the repository, not from the page")
                if f.get("project") and f["project"] not in sentence.project_list():
                    raise core.Refused(f"unknown project: {f['project']}")
                if f.get("engine") == "browsie" and f.get("profile") not in sentence.agent_profiles():
                    raise core.Refused(f"unknown Browsie profile: {f.get('profile') or 'none'}")
                if isinstance(f.get("time_limit"), str) and f["time_limit"].isdigit():
                    f["time_limit"] = int(f["time_limit"])
                ident = sentence.free_id(str(f.get("name", "")))   # derived from the final name, not from the model's proposal
                path = core.write_sheet(ident, f)
                done = core.apply()
                inventory(fresh=True)
                git_push(f"Routines: new task \"{f.get('name', ident)}\"", path)
                return self._json({"ok": True, "id": ident, **({"faits": done} if old else {"done": done})})
            if u == "/api/hermes/pause":
                refus = hermes.pause(str(d.get("id", "")), bool(d.get("pause" if "pause" in d else "paused")))
                if refus:
                    raise core.Refused(refus)
                inventory(fresh=True)
                return self._json({"ok": True})
            if u == "/api/settings":
                d = compat.keys(compat.SETTINGS, d)
                changes = {}
                for k in ("reading_engine", "default_engine"):
                    if k in d:
                        if engines.unknown_engine(str(d[k])):
                            raise core.Refused(f"unknown engine: {d[k]}")
                        changes[k] = str(d[k])
                if "chains" in d:
                    try:
                        chains.save(d["chains"])
                    except ValueError as exc:
                        raise core.Refused(str(exc)) from exc
                r = engines.write_settings(changes)
                return self._json({"ok": True, **({"reglages": compat.old_keys(compat.SETTINGS, r)} if old else {"settings": r})})
            return self._error("unknown action", 404)
        except core.Refused as exc:
            return self._error(str(exc), 400)
        except Exception as exc:
            traceback.print_exc()
            return self._error(f"server error: {exc}", 500)


OLD_POSTS = {"/api/lancer": "/api/launch", "/api/alerte": "/api/alert", "/api/brouillon": "/api/draft",
             "/api/phrase": "/api/sentence", "/api/creer": "/api/create", "/api/reglages": "/api/settings"}


def _catch_up_at_start() -> None:
    """Three minutes after startup (network and local services back up): runs cut by a shutdown or a crash start again once."""
    time.sleep(int(os.environ.get("ROUTINES_CATCH_UP_S", "180")))
    try:
        done = core.catch_up()
        if done:
            print("catch-up: " + ", ".join(done), flush=True)
    except Exception:
        traceback.print_exc()


def main() -> None:
    host, port = os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", "8410"))
    threading.Thread(target=_refresh_loop, daemon=True).start()
    threading.Thread(target=_catch_up_at_start, daemon=True).start()
    ThreadingHTTPServer.request_queue_size = 128   # a burst of requests (icons, thumbnails) overflowed the default backlog of 5: the browser retried each refused connection 1 s later
    srv = ThreadingHTTPServer((host, port), Page)
    srv.daemon_threads = True
    print(f"Routines on http://{host}:{port}", flush=True)
    srv.serve_forever()

