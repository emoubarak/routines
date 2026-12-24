#!/usr/bin/env python3
"""Server of the Routines page (standard library only).

    python3 -I serveur.py                     # http://127.0.0.1:8410 (HOST and PORT change it)

Read: /api/etat (tasks, other schedules of the machine, runs, drafts; ?frais=1 reads the inventory again),
/api/tache?id=, /api/passage?tache=&p=, /api/moteurs, /api/journal?unite=, /api/quand?q=, /api/media.
Write (header X-Routines: 1, JSON): /api/lancer, /api/pause, /api/alerte (hide a failure), /api/brouillon,
/api/phrase, /api/creer, /api/reglages.
The browser only sends ids, known actions and the allowed fields of a task sheet (CHAMPS_PAGE): never a path, a command
or a script (those are added through a sheet in the repository). There is no login: see the README.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI))
import config  # noqa: E402
import hermes  # noqa: E402
import ia  # noqa: E402
import phrase  # noqa: E402
import routines  # noqa: E402

WEB = ICI / "web"
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
         ".webp": "image/webp", ".gif": "image/gif", ".mp4": "video/mp4", ".webm": "video/webm", ".pdf": "application/pdf", ".webmanifest": "application/manifest+json"}
STATIQUE = {"/": "index.html", "/app.js": "app.js", "/theme.js": "theme.js", "/style.css": "style.css", "/apple-ui.css": "apple-ui.css",
            "/sw.js": "sw.js", "/manifest.webmanifest": "manifest.webmanifest", "/favicon.svg": "favicon.svg",
            "/fonts/Inter.woff2": "fonts/Inter.woff2", "/vendor/marked.min.js": "vendor/marked.min.js"}
STATIQUE.update({f"/icons/{n}": f"icons/{n}" for n in ("icon-192.png", "icon-512.png", "maskable-192.png",
                                                        "maskable-512.png", "apple-touch-icon.png")})
INVENTAIRE_TTL = 60
_inv = {"t": 0.0, "d": None}
_inv_calcul = threading.Lock()
# the page only runs its own scripts: a booby-trapped link or HTML in a result cannot call anything
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; media-src 'self'; connect-src 'self'; "
       "font-src 'self'; frame-ancestors 'self' " + os.environ.get("ROUTINES_FRAME", "") + "; base-uri 'none'; form-action 'self'")
CHAMPS_PAGE = {"nom", "description", "quand", "moteur", "consigne", "projet", "profil", "sites", "sortie", "notifier", "delai_max"}
def hotes_permis() -> set[str]:
    port = os.environ.get("PORT", "8410")
    h = {f"{os.environ.get('HOST', '127.0.0.1')}:{port}", f"127.0.0.1:{port}", f"localhost:{port}"}
    return h | {x.strip().lower() for x in os.environ.get("ROUTINES_ALLOWED_HOSTS", "").split(",") if x.strip()}


def inventaire(frais: bool = False) -> dict:
    """The last inventory; one scan at a time, other requests get the previous one without waiting.
    A failed scan keeps the previous one (one unreadable timer does not take the page down)."""
    if not frais and _inv["d"] and time.time() - _inv["t"] <= INVENTAIRE_TTL:
        return _inv["d"]
    if not _inv_calcul.acquire(blocking=_inv["d"] is None):
        return _inv["d"]
    try:
        _inv["d"], _inv["t"] = routines.inventaire(), time.time()
    except Exception:
        traceback.print_exc()
        if _inv["d"] is None:
            _inv["d"] = {"minuteurs": [], "crontab": [], "agents": [], "hermes": [], "lu": 0}
        _inv["t"] = time.time()
    finally:
        _inv_calcul.release()
    return _inv["d"]


def _rafraichir_en_fond() -> None:
    while True:
        try:
            inventaire(frais=True)
        except Exception:
            traceback.print_exc()
        try:
            routines.balayer_telegram()   # handled messages (drafts approved, failure settled) leave the chat
        except Exception:
            traceback.print_exc()
        time.sleep(INVENTAIRE_TTL)


def _liens() -> list[dict]:
    """Links to your other tools, shown on the Settings page (ROUTINES_LINKS: {"links": [{nom, detail, url}]})."""
    return [x for x in config.json_fichier("ROUTINES_LINKS").get("links", []) if str(x.get("url", "")).startswith("http")]


_git_verrou = threading.Lock()


def git_pousser(message: str, chemin: Path) -> None:
    """ROUTINES_GIT_PUSH=1: a sheet created from the page is committed and pushed, in the repository that holds it."""
    if os.environ.get("ROUTINES_GIT_PUSH") != "1":
        return

    def faire():
        with _git_verrou:
            try:
                git = lambda *a, t=30: subprocess.run(["git", *a], cwd=chemin.parent, capture_output=True, text=True, timeout=t)
                git("add", "--", chemin.name)
                if git("commit", "-q", "-m", message, "--", chemin.name).returncode == 0 and git("remote").stdout.strip():
                    git("push", "-q", "origin", "HEAD", t=60)
            except Exception:
                traceback.print_exc()
    threading.Thread(target=faire, daemon=True).start()


def etat(frais: bool = False) -> dict:
    inv = inventaire(frais)
    taches = routines.vue_taches(inv["minuteurs"])
    semaine = time.time() - 7 * 86400
    # the latest 300 runs for the lists, PLUS every run of the last 7 days (the failures of a slow task stay visible
    # when another task runs often)
    vue = {}
    for j in routines.passages(limite=300) + routines.passages_fenetre(semaine):
        vue[(j.get("tache"), j.get("passage"))] = {k: v for k, v in j.items() if k not in ("resultat", "journal")}
    pas = sorted(routines.regler_alertes(list(vue.values())), key=lambda j: j.get("debut", 0), reverse=True)
    # a pause set after a failure, not by the script: the task is stopped on purpose, shown as one line without badge.
    # A script that pauses itself waits for a decision: it stays in "Needs you"
    pauses = routines.etat().get("pauses", {})
    for j in pas:
        p = pauses.get(j.get("tache"))
        if j.get("statut") in routines.ECHECS and not j.get("regle") and p and p.get("par") != "script" and p.get("depuis", 0) > j.get("debut", 0):
            j["regle"] = "pause"
    brouillons = routines.brouillons_tous()
    # the page gets the latest 300, plus the failures of the last 7 days and what is running (not thousands of successes)
    envoi = [j for i, j in enumerate(pas) if i < 300 or j["statut"] == "en_cours"
             or (j["statut"] in routines.ECHECS and j.get("debut", 0) > semaine)]
    return {"maintenant": time.time(), "taches": taches, "passages": envoi, "brouillons": brouillons,
            "autres": {"minuteurs": [m for m in inv["minuteurs"] if not m["notre"]], "crontab": inv["crontab"],
                       "agents": inv["agents"], "hermes": inv.get("hermes", [])},
            "inventaire_lu": inv["lu"], "liens": _liens(),
            "natures": dict(routines.TRADUCTIONS.get("natures", [])), "telegram": routines._telegram() is not None,
            "compteurs": {"a_valider": sum(b["statut"] == "a_valider" for b in brouillons),
                          "en_cours": sum(j["statut"] == "en_cours" for j in pas),
                          "echecs7": sum(j["statut"] in routines.ECHECS and j.get("debut", 0) > semaine for j in pas),
                          "alertes": sum(j["statut"] in routines.ECHECS and j.get("debut", 0) > semaine and not j.get("regle")
                                         for j in pas)}}


def journal_unite(unite: str) -> str:
    connues = {m["unite"]: m["service"] for m in inventaire()["minuteurs"]}
    if unite not in connues:
        raise routines.Refus("unknown unit")
    p = subprocess.run(["journalctl", "--user", "-u", connues[unite], "-n", "300", "--no-pager", "-o", "short-iso"],
                       capture_output=True, text=True, timeout=20)
    return p.stdout[-60000:] or "The log is empty."


class Page(BaseHTTPRequestHandler):
    server_version = "routines"

    def log_message(self, fmt, *args):
        if os.environ.get("ROUTINES_LOG"):
            super().log_message(fmt, *args)

    def _envoyer(self, code: int, corps: bytes, type_: str, cache: str = "no-store") -> None:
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
        taille, debut, fin, code = f.stat().st_size, 0, f.stat().st_size - 1, 200
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", (self.headers.get("Range") or "").strip())
        if m and (m[1] or m[2]):
            debut = int(m[1]) if m[1] else max(0, taille - int(m[2]))
            fin = min(int(m[2]), taille - 1) if m[1] and m[2] else taille - 1
            code = 206 if debut <= fin else 416
        try:
            self.send_response(code)
            self.send_header("Content-Type", TYPES[f.suffix.lower()])
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "private, max-age=3600")
            if code == 416:
                self.send_header("Content-Range", f"bytes */{taille}")
            elif code == 206:
                self.send_header("Content-Range", f"bytes {debut}-{fin}/{taille}")
            reste = 0 if code == 416 else fin - debut + 1
            self.send_header("Content-Length", str(reste))
            self.end_headers()
            with f.open("rb") as h:
                h.seek(debut)
                while reste > 0 and (bloc := h.read(min(reste, 1 << 18))):
                    self.wfile.write(bloc)
                    reste -= len(bloc)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def _json(self, d, code: int = 200) -> None:
        self._envoyer(code, json.dumps(d, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _hote_ok(self) -> bool:
        if (self.headers.get("Host") or "").lower() not in hotes_permis():
            self._json({"erreur": "address not allowed"}, 421)
            return False
        return True

    def do_GET(self):
        if not self._hote_ok():
            return
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path in STATIQUE:
                f = WEB / STATIQUE[u.path]
                cache = "no-cache" if f.suffix in (".html", ".js", ".css", ".webmanifest") else "max-age=86400"
                corps = f.read_bytes()
                if u.path == "/theme.js":
                    corps = f"const HUB = {json.dumps(os.environ.get('ROUTINES_FRAME', ''))};\n".encode() + corps
                return self._envoyer(200, corps, TYPES.get(f.suffix, "application/octet-stream"), cache)
            if u.path == "/api/media":
                return self._media(routines.fichier_media(q.get("tache", ""), q.get("p", ""), q.get("f", "")))
            if u.path == "/api/etat":
                return self._json(etat(q.get("frais") == "1"))
            if u.path == "/api/passage":
                return self._json(routines.passage(q.get("tache", ""), q.get("p", "")))
            if u.path == "/api/tache":
                t = routines.fiche(q.get("id", ""))
                try:
                    prochains = routines.quand(t["quand"], 5)["prochains"] if t.get("quand") else []
                except routines.Refus:
                    prochains = []
                return self._json({"fiche": {k: v for k, v in t.items()}, "problemes": routines.verifier(t),
                                   "prochains": prochains, "passages": routines.regler_alertes(routines.passages(t["id"], 100)),
                                   "pause": t["id"] in routines.etat().get("pauses", {})})
            if u.path == "/api/moteurs":
                return self._json({"moteurs": ia.moteurs(), "reglages": ia.reglages(), "projets": phrase.projets(),
                                   "profils": phrase.profils_agents()})
            if u.path == "/api/journal":
                return self._json({"journal": journal_unite(q.get("unite", ""))})
            if u.path == "/api/quand":
                return self._json(routines.quand(q.get("q", ""), 3))
            return self._json({"erreur": "unknown page"}, 404)
        except routines.Refus as exc:
            return self._json({"erreur": str(exc)}, 400)
        except Exception as exc:
            traceback.print_exc()
            return self._json({"erreur": f"server error: {exc}"}, 500)

    def do_POST(self):
        if not self._hote_ok():
            return
        if self.headers.get("X-Routines") != "1":
            return self._json({"erreur": "missing X-Routines header"}, 403)
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if not 0 <= n <= 200_000:
                return self._json({"erreur": "request size not allowed"}, 400)
            d = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(d, dict):
                raise ValueError
        except ValueError:
            return self._json({"erreur": "unreadable JSON"}, 400)
        u = urlparse(self.path).path
        try:
            if u == "/api/lancer":
                routines.demander_lancement(str(d.get("id", "")))
                return self._json({"ok": True})
            if u == "/api/pause":
                routines.mettre_en_pause(str(d.get("id", "")), bool(d.get("pause")), par="page")
                inventaire(frais=True)
                return self._json({"ok": True})
            if u == "/api/alerte":
                routines.masquer_alerte(str(d.get("tache", "")), str(d.get("passage", "")), d.get("masquer", True) is not False)
                return self._json({"ok": True})
            if u == "/api/brouillon":
                b = routines.changer_brouillon(str(d.get("tache", "")), str(d.get("passage", "")), str(d.get("id", "")),
                                               str(d.get("action", "")), d.get("texte"))
                return self._json({"ok": True, "brouillon": b})
            if u == "/api/phrase":
                return self._json(phrase.comprendre(str(d.get("phrase", "")), d.get("moteur") or None))
            if u == "/api/creer":
                f0 = d.get("fiche") if isinstance(d.get("fiche"), dict) else {}
                hors = sorted(set(f0) - CHAMPS_PAGE)
                if hors:
                    raise routines.Refus(f"field not allowed from the page: {', '.join(hors)} (a command or a folder is added through a task file in the repository)")
                f = dict(f0)
                if "moteur" in f:
                    f["moteur"] = routines.ALIAS.get(f["moteur"], f["moteur"])
                if f.get("moteur") == "script":
                    raise routines.Refus("a \u201cscript\u201d task is added through a task file in the repository, not from the page")
                if f.get("projet") and f["projet"] not in phrase.projets():
                    raise routines.Refus(f"unknown project: {f['projet']}")
                if f.get("moteur") == "browser-agents" and f.get("profil") not in phrase.profils_agents():
                    raise routines.Refus(f"unknown browser-agents profile: {f.get('profil') or 'none'}")
                if isinstance(f.get("delai_max"), str) and f["delai_max"].isdigit():
                    f["delai_max"] = int(f["delai_max"])
                ident = phrase.id_libre(str(f.get("nom", "")))   # derived from the final name, not from the model's proposal
                chemin = routines.ecrire_fiche(ident, f)
                faits = routines.appliquer()
                inventaire(frais=True)
                git_pousser(f"Routines: new task \"{f.get('nom', ident)}\"", chemin)
                return self._json({"ok": True, "id": ident, "faits": faits})
            if u == "/api/hermes/pause":
                refus = hermes.pause(str(d.get("id", "")), bool(d.get("pause")))
                if refus:
                    raise routines.Refus(refus)
                inventaire(frais=True)
                return self._json({"ok": True})
            if u == "/api/reglages":
                ch = {}
                for k in ("lecture", "moteur_defaut"):
                    if k in d:
                        if ia.moteur_inconnu(str(d[k])):
                            raise routines.Refus(f"unknown engine: {d[k]}")
                        ch[k] = str(d[k])
                return self._json({"ok": True, "reglages": ia.ecrire_reglages(ch)})
            return self._json({"erreur": "unknown action"}, 404)
        except routines.Refus as exc:
            return self._json({"erreur": str(exc)}, 400)
        except Exception as exc:
            traceback.print_exc()
            return self._json({"erreur": f"server error: {exc}"}, 500)


def _rattraper_au_demarrage() -> None:
    """Three minutes after startup (network and local services back up): runs cut by a shutdown or a crash start again once."""
    time.sleep(int(os.environ.get("ROUTINES_RATTRAPAGE_S", "180")))
    try:
        faits = routines.rattraper()
        if faits:
            print("catch-up: " + ", ".join(faits), flush=True)
    except Exception:
        traceback.print_exc()


def main() -> None:
    hote, port = os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", "8410"))
    threading.Thread(target=_rafraichir_en_fond, daemon=True).start()
    threading.Thread(target=_rattraper_au_demarrage, daemon=True).start()
    ThreadingHTTPServer.request_queue_size = 128   # a burst of requests (icons, thumbnails) overflowed the default backlog of 5: the browser retried each refused connection 1 s later
    srv = ThreadingHTTPServer((hote, port), Page)
    srv.daemon_threads = True
    print(f"Routines on http://{hote}:{port}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
