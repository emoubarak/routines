"""The one place that knows the earlier names (files, keys, variables): a single old -> new table per context.

Applied at every read, so that data, task sheets and external scripts that still use the earlier names keep working;
only new names are written. The same tables, reversed, give the earlier shapes to programs that still expect them
(`routines liste`, `valides`..., GET /api/etat). Stored VALUES (statuses such as "a_valider" or "echec") are unchanged.
"""
from __future__ import annotations


def _table(text: str) -> dict[str, str]:
    return dict(p.split(":") for p in text.split())


SHEET = _table("nom:name projet:project groupe:group dossier:directory quand:when rattraper:catch_up moteur:engine "
               "modele:model consigne:instructions commande:command profil:profile sortie:output notifier:notify "
               "delai_max:time_limit actif:active attente:waiting reessais:retries reessai_min:retry_minutes "
               "env_fichier:env_file apres:after apres_max:after_max fichier:file erreur:error")
RUN = _table("tache:task passage:run nom:name moteur:engine par:by debut:started statut:status pid_debut:pid_started "
             "cout:cost resume:summary brouillons:drafts lien:link fin:finished duree:duration "
             "brouillons_normalises:drafts_normalized a_verifier:to_check reessai_min:retry_minutes "
             "explication:explanation reparation:repair reprise:resume_at limite:limit_label reprise_unite:resume_unit "
             "reprise_programmee:resume_scheduled arret_pc:pc_shutdown repli:fallback pause_demandee:pause_requested "
             "regle:settled regle_par:settled_by resultat:result journal:log journal_coupe:log_cut")
DRAFT = _table("titre:title contexte:context texte:text lien:link plateforme:platform statut:status nature:kind "
               "propose:proposed change_le:changed arrete:stopped limite:limit aimer:like sans_reponse:no_reply "
               "aime:liked fil:thread medias:media tache:task passage:run nom:task_name projet:project compte:account "
               "aimable:likeable")
THREAD = _table("de:from auteur:author texte:text")
REPORT = _table("a_verifier:to_check limite_claude:claude_limit")
LIMIT = _table("libelle:label reprise:resume_at reprise_iso:resume_iso heure:time connue:known")
STATE = _table("alertes_masquees:hidden_alerts")
PAUSE = _table("depuis:since par:by raison:reason")
MESSAGE = _table("tache:task passage:run genre:kind")
REPAIR = _table("passage:run")
SETTINGS = _table("lecture:reading_engine moteur_defaut:default_engine local_defaut:local_default")
LINK = _table("nom:name detail:detail url:url")
TIMER = _table("unite:unit nom:name quand:when prochain:next dernier:last en_cours:running resultat:result "
               "systeme:system commande:command dossier:directory notre:ours")
CRON = _table("quand:when commande:command nom:name")
SCHEDULE = _table("etat:state quand:when profil:profile moteur:engine nom:name lien:link erreur:error")
HERMES = _table("nom:name quand:when commande:command moteur:engine moteur_texte:engine_text ia_famille:engine_family "
                "prochain:next dernier:last erreur:error")
TASK_VIEW = _table("nom:name projet:project moteur:engine modele:model sortie:output notifier:notify delai_max:time_limit "
                   "actif:active attente:waiting quand:when profil:profile fichier:file consigne:instructions "
                   "commande:command dossier:directory quand_texte:when_text problemes:problems pause:paused "
                   "pause_par:paused_by pause_raison:pause_reason prochain:next moteur_texte:engine_text "
                   "ia_famille:engine_family en_cours:running dernier:last")
OVERVIEW = _table("maintenant:now taches:tasks passages:runs brouillons:drafts autres:others inventaire_lu:inventory_read "
                  "liens:links natures:kinds compteurs:counters")
COUNTERS = _table("a_valider:to_review en_cours:running echecs7:failures7 alertes:alerts")
OTHERS = _table("minuteurs:timers agents:agents")
SENTENCE = _table("fiche:sheet avertissements:warnings prochains:next_runs lu_par:read_by cout:cost")
MODEL_ANSWER = _table("nom:name quand:when moteur:engine consigne:instructions projet:project profil:profile "
                      "sortie:output notifier:notify")

# draft actions of POST /api/draft
ACTIONS = _table("valider:approve rejeter:reject arreter:stop remettre:restore modifier:edit aimer:like "
                 "ne_plus_aimer:unlike aimer_seul:like_only")

ENV = _table("ROUTINES_TACHES:ROUTINES_TASKS ROUTINES_DONNEES:ROUTINES_DATA ROUTINES_UNITES:ROUTINES_UNITS "
             "ROUTINES_ADRESSE:ROUTINES_ADDRESS ROUTINES_REGLAGES:ROUTINES_SETTINGS "
             "ROUTINES_RATTRAPAGE_S:ROUTINES_CATCH_UP_S")

# names inside the data folder (old, new)
FOLDERS = {"passages": "runs", "verrous": "locks", "demandes": "requests", "reparations": "repairs"}
DATA_FILES = {"etat.json": "state.json", "etat.lock": "state.lock", "appliquer.lock": "apply.lock"}
RUN_FILES = {"passage.json": "run.json", "passage.lock": "run.lock", "brouillons.json": "drafts.json",
             "brouillons.lock": "drafts.lock", "bilan.json": "report.json", "resultat.md": "result.md",
             "resultat-avant-limite.md": "result-before-limit.md",
             "brouillons-avant-limite.json": "drafts-before-limit.json", "medias": "media"}
OLD_RUN_FILE = {new: old for old, new in RUN_FILES.items()}
ACCOUNT_COLUMNS = _table("projet:project nom:name plateforme:platform identifiant:handle")


def keys(table: dict, d):
    """`d` with the earlier keys renamed. Idempotent; unknown keys are kept; a new key wins over its earlier one."""
    if not isinstance(d, dict):
        return d
    out = {}
    for k, v in d.items():
        new = table.get(k, k)
        if new != k and new in d:
            continue
        out[new] = v
    return out


def old_keys(table: dict, d):
    if not isinstance(d, dict):
        return d
    back = {new: old for old, new in table.items()}
    return {back.get(k, k): v for k, v in d.items()}


def run(d):
    d = keys(RUN, d)
    if isinstance(d, dict) and isinstance(d.get("settled_by"), dict):
        d["settled_by"] = keys(RUN, d["settled_by"])
    return d


def draft(d):
    d = keys(DRAFT, d)
    if isinstance(d, dict) and "max_chars" in d:   # the drafts hub contract's name for "limit"
        d.setdefault("limit", d.pop("max_chars"))
    if isinstance(d, dict) and isinstance(d.get("thread"), list):
        d["thread"] = [keys(THREAD, m) for m in d["thread"]]
    return d


def report(d):
    d = keys(REPORT, d)
    if isinstance(d, dict) and isinstance(d.get("claude_limit"), dict):
        d["claude_limit"] = keys(LIMIT, d["claude_limit"])
    return d


def state(d):
    d = keys(STATE, d)
    if isinstance(d, dict) and isinstance(d.get("pauses"), dict):
        d["pauses"] = {k: keys(PAUSE, v) for k, v in d["pauses"].items()}
    return d


def old_run(d):
    d = old_keys(RUN, d)
    if isinstance(d, dict) and isinstance(d.get("regle_par"), dict):
        d["regle_par"] = old_keys(RUN, d["regle_par"])
    if isinstance(d, dict) and isinstance(d.get("brouillons"), list):
        d["brouillons"] = [old_draft(b) for b in d["brouillons"]]
    return d


def old_draft(d):
    d = old_keys(DRAFT, d)
    if isinstance(d, dict) and isinstance(d.get("fil"), list):
        d["fil"] = [old_keys(THREAD, m) for m in d["fil"]]
    return d


def old_state(d):
    d = old_keys(STATE, d)
    if isinstance(d.get("pauses"), dict):
        d["pauses"] = {k: old_keys(PAUSE, v) for k, v in d["pauses"].items()}
    return d


def old_task(v):
    v = old_keys(TASK_VIEW, v)
    if isinstance(v.get("dernier"), dict):
        v["dernier"] = old_run(v["dernier"])
    return v


def old_inventory(inv: dict) -> dict:
    out = {"minuteurs": [old_keys(TIMER, m) for m in inv.get("timers", [])],
           "crontab": [old_keys(CRON, c) for c in inv.get("crontab", [])],
           "agents": [old_keys(SCHEDULE, a) | ({"pause": a["paused"]} if "paused" in a else {})
                      for a in inv.get("agents", [])],
           "hermes": []}
    for h in inv.get("hermes", []):
        j = old_keys(HERMES, h)
        if "paused" in j:
            j["pause"] = j.pop("paused")
        if isinstance(j.get("dernier"), dict):
            j["dernier"] = old_run(j["dernier"])
        out["hermes"].append(j)
    for a in out["agents"]:
        a.pop("paused", None)
    if "read_at" in inv:
        out["lu"] = inv["read_at"]
    return out


def old_overview(d: dict) -> dict:
    """GET /api/etat, the shape of before."""
    others = d.get("others", {})
    inv = old_inventory(others)
    out = old_keys(OVERVIEW, d)
    out["taches"] = [old_task(t) for t in d.get("tasks", [])]
    out["passages"] = [old_run(j) for j in d.get("runs", [])]
    out["brouillons"] = [old_draft(b) for b in d.get("drafts", [])]
    out["autres"] = {k: inv[k] for k in ("minuteurs", "crontab", "agents", "hermes")}
    out["liens"] = [old_keys(LINK, x) for x in d.get("links", [])]
    out["compteurs"] = old_keys(COUNTERS, d.get("counters", {}))
    return out
