// Routines: the page. Views: #today, #schedule, #to-review, #history, #task/<id>, #run/<id>/<timestamp>, #settings.
"use strict";
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const S = {etat: null, moteurs: null, f: {src: "toutes", etat: "toutes", ia: "toutes", q: "", bst: "a_valider", bpr: "", bco: "", bpf: "", bna: "", bta: "", bq: "", btri: "recents", hst: "tous", hq: "", hn: 50}, edits: {}};
const ICONES = {
  today: '<path d="M3 12h4l3-8 4 16 3-8h4"/>',
  schedule: '<rect x="3" y="4" width="18" height="17" rx="3"/><path d="M3 9h18M8 2v4M16 2v4"/>',
  "to-review": '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13 7l4 4"/>',
  history: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  settings: '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M2 12h3M19 12h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1"/>',
};
const ECHECS = ["echec", "delai", "interrompu"];
const STATUTS = {ok: ["ok", "Succeeded"], echec: ["bad", "Failed"], delai: ["bad", "Timed out"], interrompu: ["warn", "Interrupted"],
  en_cours: ["run", "Running"], limite: ["warn", "Waiting for Claude limit"]};
const BST = {a_valider: ["warn", "To review"], valide: ["ok", "Approved"], rejete: ["idle", "Rejected"], publie: ["run", "Published"]};
const titreB = t => String(t || "");
const PAR = {reparation: "by the agent that fixed it", minuteur: "by the schedule", page: "from the page", terminal: "from the terminal", reessai: "as a retry", rattrapage: "as a catch-up"};
// ---- helpers --------------------------------------------------------------------------------------------------
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const ic = (n, t = 18) => `<svg width="${t}" height="${t}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${ICONES[n] || ""}</svg>`;
const pill = (cls, txt) => `<span class="pill ${cls}">${esc(txt)}</span>`;
const statut = s => pill(...(STATUTS[s] || ["idle", s || "unknown"]));
// Failure settled since (a later run succeeded): shown as "Fixed", not "Failed"
const fixe = j => j.regle === "resolu" && j.regle_par;
const ANCIENNES = {aujourdhui: "today", planning: "schedule", "a-valider": "to-review", historique: "history", tache: "task",
  passage: "run", reglages: "settings"};
function rediriger() {
  const [v, ...reste] = location.hash.slice(1).split("/");
  if (Object.hasOwn(ANCIENNES, v)) { location.replace("#" + [ANCIENNES[v], ...reste].join("/")); return true; }
  return false;
}
rediriger();
const texteFixe = j => `Fixed: ${j.regle_par.par === "reparation" ? "repaired by the agent, " : ""}run of ${quandDate(j.regle_par.debut)} succeeded`;
const statutJ = j => fixe(j) ? `<span class="pill ok" title="${esc(texteFixe(j))}">Fixed</span>` : statut(j.statut);
const plur = (n, mot, pluriel = mot + "s") => `${n} ${n === 1 ? mot : pluriel}`;
const JOURS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"], MOIS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function quandDate(ts, court) {
  if (!ts) return "unknown date";
  const d = new Date(ts * 1000), now = new Date();
  const h = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  const j0 = new Date(now.getFullYear(), now.getMonth(), now.getDate()), jd = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  const ecart = Math.round((jd - j0) / 86400000);
  if (ecart === 0) return `today ${h}`;
  if (ecart === 1) return `tomorrow ${h}`;
  if (ecart === -1) return `yesterday ${h}`;
  const date = `${JOURS[d.getDay()]} ${d.getDate()} ${MOIS[d.getMonth()]}`;
  return court ? date : `${date} ${h}`;
}
function relatif(ts) {
  if (!ts) return "";
  const s = Math.round(ts - Date.now() / 1000), a = Math.abs(s);
  const t = a < 60 ? `${a} s` : a < 3600 ? `${Math.round(a / 60)} min` : a < 86400 ? `${Math.round(a / 3600)} h` : plur(Math.round(a / 86400), "day");
  return s >= 0 ? `in ${t}` : `${t} ago`;
}
// systemd only re-arms a timer when the service it started ends: for that minute its "next" time is already past.
// The next run of a Routines task is recomputed server side; other timers are read as they are, never shown as "… ago".
const battement = ts => ts && ts <= S.etat.maintenant + 2;
const relatifProchain = ts => battement(ts) ? "starting now" : relatif(ts);
const prochainCell = ts => !ts ? '<span class="muted">none planned</span>' : battement(ts) ? '<span class="muted">starting now</span>' : `${quandDate(ts)}<small>${relatif(ts)}</small>`;
const duree = s => s == null ? "not measured" : s < 60 ? `${s} s` : s < 3600 ? `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")} s` : `${Math.floor(s / 3600)} h ${Math.floor(s % 3600 / 60)} min`;
function cout(j, long) {
  if (j.cout == null) return "not counted";
  const v = `$${j.cout.toFixed(j.cout < 0.1 ? 3 : 2)}`;
  if (!/^(haiku|sonnet|opus|agy-hydrogen|agy-carbon|agy-neon)$/.test(j.moteur || "")) return v;
  return long ? `≈ ${v} (API equivalent, included in the Claude subscription)` : `<span title="API equivalent: included in the Claude subscription">≈ ${v}</span>`;
}
const tactile = () => matchMedia("(pointer:coarse)").matches;
// unavailable button: greyed but still tappable, to say why (a title does not show on touch)
const indispo = raison => raison ? `aria-disabled="true" data-raison="${esc(raison)}" title="${esc(raison)}"` : "";
function toast(txt, mauvais, annuler) {
  const t = $("#toast");
  t.textContent = txt; t.className = "on" + (mauvais ? " bad" : "");
  if (annuler) {   // a wrong click can be undone (Approve and Reject sit side by side)
    const b = document.createElement("button");
    b.type = "button"; b.textContent = "Undo"; b.className = "annuler";
    b.addEventListener("click", () => { t.className = ""; annuler(); });
    t.append(" ", b);
  }
  clearTimeout(toast.t); toast.t = setTimeout(() => t.className = "", Math.max(mauvais || annuler ? 6000 : 2600, Math.min(10000, txt.length * 45)));
}
async function api(chemin, corps) {
  const opts = corps === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json", "X-Routines": "1"}, body: JSON.stringify(corps)};
  let r;
  try { r = await fetch(chemin, opts); } catch (e) { throw new Error("The Routines server is not responding"); }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.erreur || `error ${r.status}`);
  return d;
}
function md(texte) {
  if (!window.marked) return `<pre class="texte">${esc(texte)}</pre>`;
  const r = new marked.Renderer();
  r.html = t => esc(typeof t === "string" ? t : t.text);   // the HTML of a result (text from the web) is displayed, never executed
  // links: http(s) and anchors only (no javascript:); images: never loaded (tracking), a link instead
  const lien = (href, title, text) => {
    if (href && typeof href === "object") ({href, title, text} = href);
    const u = String(href || "").trim();
    if (!/^(https?:\/\/|#)/i.test(u)) return esc(typeof text === "string" ? text.replace(/<[^>]*>/g, "") : u);
    const dehors = u.startsWith("#") ? "" : ' target="_blank" rel="noopener noreferrer"';
    return `<a href="${esc(u)}"${dehors}${title ? ` title="${esc(title)}"` : ""}>${text}</a>`;
  };
  r.link = lien;
  r.image = (href, title, text) => {
    if (href && typeof href === "object") ({href, title, text} = href);
    const u = String(href || "").trim();
    return /^https?:\/\//i.test(u) ? `<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">[image: ${esc(text || u)}]</a>` : esc(text || "");
  };
  return marked.parse(texte || "", {renderer: r, breaks: true});
}
function lienExterne(u) { return /^https?:\/\//.test(u || "") ? u : ""; }

// ---- custom menu (no native <select>) ---------------------------------------------------------------------------------
function menu(bouton, items, choisir, {filtre = false, valeur = null} = {}) {
  if (menu.ouvert && menu.bouton === bouton) { fermerMenu(); return; }   // second press on the same button: close
  fermerMenu();
  const m = document.createElement("div");
  m.className = "menu"; m.setAttribute("role", "menu");
  const rendre = q => {
    let html = "", grp = null;
    for (const it of items.filter(i => !q || (i.label + " " + (i.groupe || "")).toLowerCase().includes(q.toLowerCase()))) {
      if (it.groupe !== grp) { grp = it.groupe; if (grp) html += `<div class="grp">${esc(grp)}</div>`; }
      html += `<button type="button" role="menuitem" data-v="${esc(it.value)}" class="${it.value === valeur ? "sel" : ""}">${esc(it.label)}${it.rare ? '<span class="rare">rare</span>' : ""}${it.hint ? `<span class="h">${esc(it.hint)}</span>` : ""}</button>`;
    }
    $(".items", m).innerHTML = html || '<div class="grp">No results</div>';
  };
  m.innerHTML = (filtre ? '<input type="search" placeholder="Filter…" aria-label="Filter the list" enterkeyhint="search" autocomplete="off">' : "") + '<div class="items"></div>';
  // inside a modal dialog (top layer), a menu appended to body would stay hidden behind it
  (bouton.closest("dialog[open]") || document.body).appendChild(m);
  rendre("");
  const placer = () => {   // under the button, or above if there is more room; redone when the screen changes (keyboard, scroll)
    const r = bouton.getBoundingClientRect(), h = window.visualViewport?.height || innerHeight;
    m.style.minWidth = Math.min(Math.max(240, r.width), innerWidth - 24) + "px";
    const dessous = h - r.bottom - 12, dessus = r.top - 12;
    m.style.maxHeight = "";
    const naturel = Math.min(m.scrollHeight, 420);
    const enBas = dessous >= naturel || dessous >= dessus;
    m.style.maxHeight = Math.max(120, Math.min(420, enBas ? dessous : dessus)) + "px";
    m.style.top = (enBas ? r.bottom + 6 : Math.max(8, r.top - 6 - m.offsetHeight)) + "px";
    m.style.left = Math.max(12, Math.min(r.left, innerWidth - m.offsetWidth - 12)) + "px";
  };
  placer();
  menu.placer = placer;
  menu.bouton = bouton; bouton.setAttribute("aria-expanded", "true");   // menu open: tells screen readers (and agents) that the list is there
  const champ = $("input", m);
  if (champ) champ.addEventListener("input", () => rendre(champ.value));
  // keyboard: focus in the list; touch: only the current choice is highlighted
  const sel = $("button.sel", m);
  if (sel) m.scrollTop = Math.max(0, sel.offsetTop - m.clientHeight / 2);
  if (champ && !tactile()) champ.focus(); else (sel || (tactile() ? null : $("button[data-v]", m)))?.focus({preventScroll: true});
  m.addEventListener("click", e => { const b = e.target.closest("button[data-v]"); if (b) { fermerMenu(); bouton.focus(); choisir(b.dataset.v); } });
  m.addEventListener("keydown", e => {
    const bs = $$("button[data-v]", m), i = bs.indexOf(document.activeElement);
    if (e.key === "ArrowDown") { e.preventDefault(); bs[Math.min(bs.length - 1, i + 1)]?.focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); (i <= 0 && champ ? champ : bs[Math.max(0, i - 1)])?.focus(); }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); fermerMenu(); bouton.focus(); }
    else if (e.key === "Enter" && document.activeElement === champ) { e.preventDefault(); bs[0]?.click(); }
  });
  setTimeout(() => document.addEventListener("pointerdown", menu.dehors = e => { if (!m.contains(e.target) && !bouton.contains(e.target)) fermerMenu(); }), 0);
  menu.ouvert = m;
}
function fermerMenu() {
  menu.ouvert?.remove(); menu.ouvert = null; menu.placer = null;
  menu.bouton?.setAttribute("aria-expanded", "false"); menu.bouton = null;
  if (menu.dehors) document.removeEventListener("pointerdown", menu.dehors);
}

// ---- data ----------------------------------------------------------------------------------------------------------
async function charger(frais) {
  try {
    S.etat = await api("/api/etat" + (frais ? "?frais=1" : ""));
    S.erreur = null;
  } catch (e) { S.erreur = e.message; }
  rendreNav();
  $("#lu").textContent = S.erreur ? "Offline" : `Updated ${quandDate(S.etat.maintenant).replace("today ", "")}`;
  $("#lu").classList.toggle("hors", !!S.erreur);
}
async function moteurs() {
  if (!S.moteurs || Date.now() - S.moteurs.t > 60000) S.moteurs = {...await api("/api/moteurs"), t: Date.now()};
  return S.moteurs;
}
function itemsMoteurs(mo, avecSansIA) {
  const fam = {auto: "Automatic", agy: "Antigravity (Google)", claude: "Claude", local: "Local model (llama-swap)", openrouter: "OpenRouter"};
  const it = mo.moteurs.map(m => ({value: m.cle, label: m.libelle.replace(/ \((subscription|OpenRouter|local)\)$/, ""), groupe: fam[m.famille],
    rare: m.famille === "openrouter", hint: m.famille === "local" ? (m.charge ? "loaded" : "not loaded") : ""}));
  if (avecSansIA) it.unshift({value: "browser-agents", label: "browser-agents: browser logged in to an account", groupe: "No model chosen here"});
  return it;
}
const libMoteur = (mo, cle) => cle === "browser-agents" ? "browser-agents (logged-in browser)" : cle === "script" ? "Script (no AI)" : (mo?.moteurs.find(m => m.cle === cle)?.libelle || cle);

// ---- navigation ------------------------------------------------------------------------------------------------------
function rendreNav() {
  const c = S.etat?.compteurs || {};
  const lien = (h, l, n, cls) => `<a href="#${h}" data-v="${h}">${ic(h)}<span>${l}</span>${n ? `<span class="n ${cls || ""}">${n}</span>` : ""}</a>`;
  $("#nav").innerHTML = lien("today", "Today", c.en_cours ? `${c.en_cours}<span class="txt"> running</span>` : "", "bleu") +
    lien("schedule", "Schedule", "") +
    lien("to-review", "To review", c.a_valider || "", "orange") +
    lien("history", "History", S.etat ? echecsOuverts().length || "" : "", "rouge") +
    '<div class="sep"></div>' + lien("settings", "Settings", "");
  const v = (location.hash.slice(1) || "today").split("/")[0];
  const actif = {task: "schedule", run: "history"}[v] || v;
  $$("#nav a").forEach(a => { a.classList.toggle("on", a.dataset.v === actif); a.toggleAttribute("aria-current", a.dataset.v === actif); });
  document.title = (c.a_valider ? `(${c.a_valider}) ` : "") + "Routines";
}
function enEdition() {
  const a = document.activeElement;
  return (a && /^(TEXTAREA|INPUT)$/.test(a.tagName) && $("#vue").contains(a)) || $("#dlg").open || menu.ouvert || $("#vue [data-confirme]") || $$("#vue video").some(v => !v.paused);
}
async function router(rafraichir) {
  if (rafraichir && enEdition()) return;
  const tour = router.tour = (router.tour || 0) + 1;   // a slow answer for a view already left does not replace the current view
  const [v, a, b] = (location.hash.slice(1) || "today").split("/").map(decodeURIComponent);
  rendreNav();
  const vue = $("#vue");
  if (!S.etat && S.erreur) { vue.innerHTML = erreurPage(S.erreur); return; }
  if (!S.etat) return;
  const y = scrollY;
  try {
    const vues = {today: aujourdhui, schedule: planning, "to-review": aValider, history: historique, task: () => tache(a), run: () => passageVue(a, b), settings: reglages};
    const html = await (Object.hasOwn(vues, v) ? vues[v] : aujourdhui)();
    if ((rafraichir && enEdition()) || tour !== router.tour) return;
    const plis = rafraichir ? new Map($$("details", vue).map(d => [clePli(d), d.open])) : new Map();
    const focus = rafraichir && vue.contains(document.activeElement) ? cleFocus(document.activeElement) : "";
    // already loaded media stay in place (no reload nor lost scroll every 10 s)
    const medias = rafraichir ? new Map($$("[data-medias]", vue).map(m => [m.dataset.medias, [m, $(".bande", m)?.scrollLeft || 0]])) : new Map();
    vue.innerHTML = `<div class="page">${html}</div>`;
    for (const m of $$("[data-medias]", vue)) { const o = medias.get(m.dataset.medias); if (o) { m.replaceWith(o[0]); const b = $(".bande", o[0]); if (b) b.scrollLeft = o[1]; } }
    for (const d of $$("details", vue)) { const o = plis.get(clePli(d)); if (o !== undefined) d.open = o; }
    if (focus) { try { $(focus, vue)?.focus({preventScroll: true}); } catch {} }
    brancher(vue);
    if (rafraichir) scrollTo(0, y);
  } catch (e) { if (tour === router.tour) vue.innerHTML = erreurPage(e.message); }
}
// refresh every 10 s: find the same open section and the same button (keyboard) in the new page
const clePli = d => (d.closest("[data-cle]")?.dataset.cle || "") + "|" + ($("summary", d)?.textContent || "").replace(/\s*\(\d+\)/, "");
function cleFocus(el) {
  const attrs = ["data-act", "data-id", "data-p", "data-b", "data-f", "data-v", "data-unite", "data-href", "href", "id"].filter(a => el.hasAttribute(a));
  if (!attrs.length) return "";
  const carte = el.closest("[data-cle]");
  return (carte ? `[data-cle="${CSS.escape(carte.dataset.cle)}"] ` : "") + el.tagName.toLowerCase() + attrs.map(a => `[${a}="${CSS.escape(el.getAttribute(a))}"]`).join("");
}
const erreurPage = m => `<div class="page"><div class="vide"><b>Can't load Routines</b><span>${esc(m)}</span><button class="btn pri" data-act="recharger">Retry</button></div></div>`;
const titre = (t, sub, actions = "", fil = "", tip = "") => `${fil ? `<div class="fil">${fil}</div>` : ""}<div class="titre"><div><h1${tip ? ` title="${esc(tip)}"` : ""}>${esc(t)}</h1>${sub ? `<div class="sub">${sub}</div>` : ""}</div><div class="actions">${actions}</div></div>`;

// failures of the last 7 days waiting for an action (or with the given `regle`), one entry per task, newest first
function echecsOuverts(regle) {
  const par = new Map();
  for (const j of S.etat.passages) {
    if (!ECHECS.includes(j.statut) || j.debut <= S.etat.maintenant - 7 * 86400 || (regle ? j.regle !== regle : j.regle)) continue;
    if (!par.has(j.tache)) par.set(j.tache, []);
    par.get(j.tache).push(j);
  }
  return [...par.values()];
}
const FREQUENT = /^(every \d+ min|every minute)/;
const ligneProch = p => `<a class="ligne l-proch" href="${esc(p.lien)}"><div class="nom">${esc(p.nom)}</div><div class="cel">${prochainCell(p.quand)}</div><div class="cel"><span class="puce ${p.src === "Routines" ? "src" : ""}">${p.src}</span></div><div class="cel cache-m"></div><div></div></a>`;

// ---- Today -------------------------------------------------------------------------------------------------------
function prochainsTous(heures) {
  const lim = S.etat.maintenant + heures * 3600, out = [];
  for (const t of S.etat.taches) if (t.prochain && t.prochain < lim) out.push({nom: t.nom, quand: t.prochain, src: "Routines", lien: `#task/${t.id}`, frequent: FREQUENT.test(t.quand_texte || "")});
  for (const m of S.etat.autres.minuteurs) {
    if (!m.prochain || m.prochain > lim || m.systeme || FREQUENT.test(m.quand)) continue;   // reruns every few minutes would drown the list
    out.push({nom: m.nom, quand: m.prochain, src: "PC timer", lien: "#schedule"});
  }
  return out.sort((a, b) => a.quand - b.quand);
}
function heureReprise(ts) {
  const d = new Date(ts * 1000), auj = new Date().toDateString() === d.toDateString();
  return d.toLocaleString("en-GB", auj ? {hour: "2-digit", minute: "2-digit"} : {month: "short", day: "numeric", hour: "2-digit", minute: "2-digit"});
}
function aujourdhui() {
  const e = S.etat, c = e.compteurs, now = e.maintenant;
  const enCours = e.passages.filter(j => j.statut === "en_cours");
  const rates = e.passages.filter(j => ECHECS.includes(j.statut) && j.debut > now - 7 * 86400).length;
  const ouverts = echecsOuverts();   // neither hidden, nor followed by a success, nor paused since
  const proch = prochainsTous(24), prochain = prochainsTous(24 * 366).find(p => p.src === "Routines");
  let h = titre("Today", "", `<button class="btn" data-act="actualiser">Refresh</button>`, "", "Scheduled AI tasks: what is running, what waits for your approval, what is coming.");
  // a card only for what has a value; the rest in one discreet line
  const cartes = [], calme = [];
  const chiffre = (n, cls, href, lib, extra = "", tip = "") => n
    ? cartes.push(`<a class="kpi ${cls}" href="${href}" ${extra} title="${esc(tip)}"><div class="v">${n}</div><div class="l">${lib}</div></a>`)
    : calme.push(`<a href="${href}" ${extra} title="${esc(tip)}">0 ${lib.toLowerCase()}</a>`);
  chiffre(enCours.length, "run", "#history", "Running");
  chiffre(c.a_valider, "warn", "#to-review", "Drafts to review");
  if (ouverts.length || !rates) chiffre(ouverts.length, "bad", "#history", ouverts.length === 1 ? "Failing task" : "Failing tasks", 'data-filtre-echecs="1"', `${plur(rates, "failed run")} in 7 days, settled ones included`);
  if (!ouverts.length && rates) calme.push(`<a href="#history" data-filtre-echecs="1">${plur(rates, "failed run")} in 7 days, none waiting</a>`);
  calme.push(prochain ? `<a href="${esc(prochain.lien)}">Next routine ${relatifProchain(prochain.quand)}: ${esc(prochain.nom)}</a>` : `<a href="#schedule">No routine scheduled</a>`);
  if (cartes.length) h += `<div class="kpis">${cartes.join("")}</div>`;
  h += `<div class="calme">${calme.join("")}</div>`;
  if (enCours.length) h += `<section><div class="head"><h2>Running</h2></div><div class="lignes">${enCours.map(lignePassage).join("")}</div></section>`;
  const aFaire = [];
  if (c.a_valider) aFaire.push(`<div class="alerte attention"><div class="ic">!</div><div><b>${plur(c.a_valider, "draft")} to review</b><div class="det">Nothing is published without your approval.</div></div><div class="cs"><a class="btn pri" href="#to-review">Review</a></div></div>`);
  for (const js of ouverts) {
    const j = js[0], quoi = js.length > 1 ? `failed ${js.length} times` : (STATUTS[j.statut] || [, j.statut])[1].toLowerCase();
    aFaire.push(`<div class="alerte grave"><div class="ic">×</div><div><b>${esc(j.nom)}: ${esc(quoi)}</b><div class="det resume">${js.length > 1 ? "last " : ""}${quandDate(j.debut)} · ${esc(j.explication || j.resume || "see the log")}</div></div><div class="cs"><a class="btn" href="#run/${esc(j.tache)}/${esc(j.passage)}">View</a><button class="btn" data-act="lancer" data-id="${esc(j.tache)}">Run again</button><button class="btn ghost" data-act="masquer" data-id="${esc(j.tache)}" data-p="${esc(js.map(x => x.passage).join(","))}" aria-label="Hide the alert \u201c${esc(j.nom)}\u201d" title="Remove from this list (the runs stay in History)">Hide</button></div></div>`);
  }
  for (const t of e.taches.filter(t => t.problemes.length)) aFaire.push(`<div class="alerte grave"><div class="ic">×</div><div><b>Task file \u201c${esc(t.nom)}\u201d rejected</b><div class="det">${esc(t.problemes.join(" ; "))}</div></div><div class="cs"><a class="btn" href="#task/${esc(t.id)}">View</a></div></div>`);
  for (const t of e.taches.filter(t => t.pause && t.pause_par === "script")) aFaire.push(`<div class="alerte attention"><div class="ic">!</div><div><b>${esc(t.nom)}: paused itself</b><div class="det resume">${esc(t.pause_raison || "Waiting for your decision")}</div></div><div class="cs"><a class="btn" href="#task/${esc(t.id)}">View</a><button class="btn" data-act="reprendre" data-id="${esc(t.id)}">Resume</button></div></div>`);
  if (!e.telegram) aFaire.push(`<div class="alerte info"><div class="ic">i</div><div><b>Telegram notifications not connected</b><div class="det">TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are missing from ~/.config/routines/telegram.env: failures will not be sent to you.</div></div></div>`);
  h += `<section><div class="head"><h2>Needs you</h2></div>${aFaire.length ? `<div class="alertes">${aFaire.join("")}</div>` : '<div class="vide ligne-calme">Nothing needs you ✓</div>'}`;
  // usage limit: not a failure, the task restarts by itself after the reset
  for (const t of e.taches) {
    const j = t.dernier;
    if (j?.statut !== "limite") continue;
    h += `<a class="discret" href="#run/${esc(t.id)}/${esc(j.passage)}">${esc(t.nom)}: waiting for the Claude usage limit. ${j.reprise_programmee === false ? "Not rescheduled (task paused or inactive): use Run" : j.reprise ? `Starts again by itself around ${esc(heureReprise(j.reprise))}` : "Starts again by itself after the reset"}${j.limite ? ` (${esc(j.limite)})` : ""}</a>`;
  }
  for (const js of echecsOuverts("pause")) h += `<a class="discret" href="#run/${esc(js[0].tache)}/${esc(js[0].passage)}">${esc(js[0].nom)}: paused after ${plur(js.length, "failed run")}, last ${quandDate(js[0].debut)}</a>`;
  h += "</section>";
  // the next few rows; the rest, including what repeats every few minutes, folded
  const tete = proch.filter(p => !p.frequent).slice(0, 4), reste = proch.filter(p => !tete.includes(p));
  h += `<section><div class="head"><h2>Next 24 hours</h2><a href="#schedule">Full schedule</a></div>${proch.length ? `${tete.length ? `<div class="lignes">${tete.map(ligneProch).join("")}</div>` : ""}${reste.length ? `<details class="pli suite"><summary>More (${reste.length})</summary><div class="lignes">${reste.map(ligneProch).join("")}</div></details>` : ""}` : '<div class="vide ligne-calme">No runs planned in the next 24 hours.</div>'}</section>`;
  // last run of each task: a block without failures fits in one line
  const vus = new Set(), derniers = e.passages.filter(j => j.statut !== "en_cours" && !vus.has(j.tache) && vus.add(j.tache)).slice(0, 8);
  const mal = derniers.filter(j => ECHECS.includes(j.statut) && !j.regle).length;
  h += `<section>${derniers.length ? `<details class="pli suite"><summary>Latest runs: ${mal ? `${mal} of ${derniers.length} tasks failed` : `no open failure (${plur(derniers.length, "task")})`}</summary><div class="lignes">${derniers.map(lignePassage).join("")}</div><p><a href="#history">Full history</a></p></details>` : '<div class="vide ligne-calme">No runs yet.</div>'}</section>`;
  return h;
}
function lignePassage(j) {
  const enc = j.statut === "en_cours";
  return `<a class="ligne l-pass" title="Started ${esc(PAR[j.par] || j.par || "")} · cost ${j.cout == null ? "not counted" : "$" + j.cout.toFixed(3)}" href="#run/${esc(j.tache)}/${esc(j.passage)}"><div class="nom">${esc(j.nom)}<small>${fixe(j) ? esc(texteFixe(j)) + " · " : ""}${esc(j.explication || j.resume || (enc ? "running…" : ""))}</small></div>
    <div class="cel">${quandDate(j.debut)}<small>${enc ? `for ${duree(Math.round(S.etat.maintenant - j.debut))}` : relatif(j.debut)}</small></div>
    <div class="cel cache-m">${enc ? "" : duree(j.duree)}<small>${j.brouillons ? plur(j.brouillons, "draft") : ""}</small></div>
    <div class="cel cache-m">${j.cout == null ? "" : cout(j)}<small>${j.par === "minuteur" ? "" : `started ${PAR[j.par] || esc(j.par || "")}`}</small></div>
    <div>${statutJ(j)}</div></a>`;
}

// ---- Schedule ----------------------------------------------------------------------------------------------------------
function planning() {
  const e = S.etat, f = S.f, q = f.q.trim().toLowerCase();
  const garde = (nom, extra = "") => !q || (nom + " " + extra).toLowerCase().includes(q);
  const voir = s => f.src === "toutes" || f.src === s;
  const iaAgent = m => !m || m === "-" ? "none" : /local/i.test(m) ? "local" : /openrouter/i.test(m) ? "openrouter" : /agy|gemini/i.test(m) ? "agy" : "other";
  const gardeIA = fam => f.ia === "toutes" || (fam || "none") === f.ia;
  const taches = e.taches.filter(t => garde(t.nom, t.description + " " + t.projet + " " + (t.moteur_texte || "")) &&
    (f.etat === "toutes" || (f.etat === "actives" ? t.actif && !t.pause : (t.pause || !t.actif))) &&
    gardeIA(t.ia_famille));
  const mins = e.autres.minuteurs.filter(m => garde(m.nom, m.commande) && (f.etat !== "pause" || !m.active) && gardeIA("none"));
  const agents = e.autres.agents.filter(j => garde(j.nom) && (f.etat !== "pause" || j.pause) && gardeIA(iaAgent(j.moteur)));
  const autres = [...(e.autres.hermes || []).map(c => ({...c, src: "Hermes"})), ...e.autres.crontab.map(c => ({...c, src: "crontab", ia_famille: "none"}))]
    .filter(c => garde(c.nom, (c.commande || "") + " " + (c.moteur_texte || "")) &&
      (f.etat === "toutes" || (c.src === "Hermes" ? (f.etat === "actives" ? !c.pause : !!c.pause) : f.etat === "actives")) &&
      gardeIA(c.ia_famille));
  const seg = (cle, opts, nom) => `<div class="seg" role="group" aria-label="${nom}">${opts.map(([v, l]) => `<button type="button" class="${f[cle] === v ? "on" : ""}" data-f="${cle}" data-v="${v}" aria-pressed="${f[cle] === v}">${l}</button>`).join("")}</div>`;
  const total = (voir("routines") ? taches.length : 0) + (voir("pc") ? mins.length : 0) + (voir("agents") ? agents.length : 0) + (voir("autres") ? autres.length : 0);
  let h = titre("Schedule", "", `<button class="btn pri" data-act="nouvelle">New task</button>`, "", "Everything scheduled on this machine. Routines tasks can be paused here; the rest is read only.");
  h += `<div class="filtres"><span class="lab">Source</span>${seg("src", [["toutes", "All"], ["routines", "Routines"], ["pc", 'PC timers'], ["agents", "browser-agents"], ["autres", "Other"]], "Source")}
    <span class="lab">Status</span>${seg("etat", [["toutes", "All"], ["actives", "Active"], ["pause", "Paused"]], "Status")}
    <span class="lab">Model</span>${seg("ia", [["toutes", "All"], ["local", "Local"], ["agy", "Antigravity"], ["openrouter", "OpenRouter"], ["none", "No AI"]], "Model")}
    <input type="search" id="q" placeholder="Search tasks…" value="${esc(f.q)}" aria-label="Search tasks" enterkeyhint="search" autocomplete="off"><span class="n" role="status">${plur(total, "result")}</span></div>`;
  const pastilles = [];
  if (f.src !== "toutes") pastilles.push(`<button data-raz="src">Source: ${{routines: "Routines", pc: "PC timers", agents: "browser-agents", autres: "Other"}[f.src]} ×</button>`);
  if (f.etat !== "toutes") pastilles.push(`<button data-raz="etat">${f.etat === "actives" ? "Active" : "Paused"} ×</button>`);
  if (f.ia !== "toutes") pastilles.push(`<button data-raz="ia">Model: ${{local: "Local", agy: "Antigravity", openrouter: "OpenRouter", none: "No AI"}[f.ia]} ×</button>`);
  if (f.q) pastilles.push(`<button data-raz="q">\u201c${esc(f.q)}\u201d ×</button>`);
  if (pastilles.length) h += `<div class="actifs">${pastilles.join("")}<button data-raz="tout">Clear all</button></div>`;
  if (voir("routines")) {
    h += `<section><div class="head"><h2>Routines tasks<span class="compte-n">${taches.length}</span></h2></div>`;
    const entete = '<div class="ligne entete l-grille"><div>Task</div><div>When</div><div>Next run</div><div>Last run</div><div class="acts"></div></div>';
    // with no filter or search: paused or inactive tasks fold under the running ones
    const range = f.etat === "toutes" && !q ? taches.filter(t => (t.pause || !t.actif) && t.pause_par !== "script" && !t.problemes.length && !t.en_cours) : [];
    const devant = taches.filter(t => !range.includes(t));
    h += taches.length ? `${devant.length ? `<div class="lignes">${entete}${devant.map(ligneTache).join("")}</div>` : ""}${range.length ? `<details class="pli suite"><summary>Paused or inactive (${range.length})</summary><div class="lignes">${range.map(ligneTache).join("")}</div></details>` : ""}`
      : `<div class="vide">${e.taches.length ? "No tasks match the filters." : "No tasks yet."}<button class="btn pri" data-act="nouvelle">Create a task</button></div>`;
    h += "</section>";
  }
  if (voir("pc")) {
    const user = mins.filter(m => !m.systeme), sys = mins.filter(m => m.systeme);
    const calmes = f.src === "toutes" && !q && f.etat === "toutes" && user.every(m => m.active && (m.en_cours || !m.dernier || m.resultat === "ok"));
    h += `<section><div class="head"><h2>PC timers<span class="compte-n">${user.length}</span></h2><span class="muted">systemd, read only</span></div>`;
    h += !user.length ? '<div class="vide ligne-calme">No timers.</div>' : calmes ? `<details class="pli suite"><summary>All timers on, no failure (${user.length})</summary><div class="lignes">${user.map(ligneMinuteur).join("")}</div></details>` : `<div class="lignes">${user.map(ligneMinuteur).join("")}</div>`;
    if (sys.length) h += `<details class="pli" style="margin-top:10px"><summary>System timers (${sys.length})</summary><div class="lignes">${sys.map(ligneMinuteur).join("")}</div></details>`;
    h += "</section>";
  }
  if (voir("agents")) {
    h += `<section><div class="head"><h2>Scheduled in browser-agents<span class="compte-n">${agents.length}</span></h2></div>`;
    h += agents.length ? `<div class="lignes">${agents.map(j => `<div class="ligne l-grille"><div class="nom">${esc(j.nom)}<small>${esc(j.profil ? `profile ${j.profil}` : "")}</small></div><div class="cel">${esc(j.quand || "")}</div><div class="cel">${esc(j.etat || "")}</div><div class="cel cache-m">${esc(j.moteur && j.moteur !== "-" ? j.moteur : "")}</div><div>${j.pause ? pill("idle", "Paused") : j.erreur ? pill("bad", "Unreachable") : pill("ok", "Active")}</div></div>`).join("")}</div>`
      : '<div class="vide ligne-calme" title="Tasks scheduled in browser-agents show up here.">Nothing scheduled.</div>';
    h += "</section>";
  }
  if (voir("autres")) {
    h += `<section><div class="head"><h2>Other schedules<span class="compte-n">${autres.length}</span></h2><span class="muted">${(e.autres.hermes || []).length ? "Hermes (pause/resume) and crontab (read only)" : "crontab, read only"}</span></div>`;
    h += autres.length ? `<div class="lignes"><div class="ligne entete l-grille"><div>Task</div><div>When</div><div>Next run</div><div>Last run</div><div class="acts"></div></div>${autres.map(c => {
      if (c.src === "Hermes") {
        const etat = c.erreur ? pill("bad", "Unreachable") : c.pause ? pill("idle", "Paused") : pill("ok", "Active");
        const sub = [c.commande, c.moteur_texte].filter(Boolean).join(" · ");
        const btn = !c.erreur && c.id ? `<button class="btn ghost" data-act="${c.pause ? "hermes-reprendre" : "hermes-pause"}" data-id="${esc(c.id)}" aria-label="${c.pause ? "Resume" : "Pause"} \u201c${esc(c.nom)}\u201d">${c.pause ? "Resume" : "Pause"}</button>` : "";
        return `<div class="ligne l-grille"><div class="nom">${esc(c.nom)} ${etat}<small>${esc(sub)}</small></div><div class="cel">${esc(c.quand || "")}</div><div class="cel">${c.prochain ? prochainCell(c.prochain) : `<span class="muted">${c.pause ? "paused" : "none planned"}</span>`}</div><div class="cel cache-m">${c.dernier ? `${statut(c.dernier.statut)}<small>${relatif(c.dernier.debut)}</small>` : '<span class="muted">never run</span>'}</div><div class="acts"><span class="puce">Hermes</span>${btn}</div></div>`;
      }
      return `<div class="ligne l-grille"><div class="nom">${esc(c.nom)}<small>${esc(c.commande || "")}</small></div><div class="cel">${esc(c.quand || "")}</div><div class="cel"></div><div class="cel cache-m"></div><div class="acts"><span class="puce">${esc(c.src)}</span></div></div>`;
    }).join("")}</div>` : '<div class="vide">Nothing in crontab.</div>';
    h += "</section>";
  }
  return h;
}
function ligneTache(t) {
  const d = t.dernier;
  const etat = t.problemes.length ? pill("bad", "Task file rejected") : t.en_cours ? pill("run", "Running") : t.pause ? pill("idle", "Paused") : !t.actif ? pill("idle", t.attente ? "Waiting" : "Inactive") : "";
  return `<div class="ligne cliquable l-grille" data-href="#task/${esc(t.id)}"><div class="nom">${esc(t.nom)} ${etat}<small>${esc(t.projet ? t.projet + " · " : "")}${esc(t.moteur_texte)}</small></div>
    <div class="cel">${esc(t.quand_texte || t.quand || "not scheduled")}</div>
    <div class="cel">${t.prochain ? prochainCell(t.prochain) : `<span class="muted">${t.pause ? "paused" : !t.actif ? "inactive" : "none planned"}</span>`}</div>
    <div class="cel">${d ? `${statut(d.statut)}<small>${relatif(d.debut)}</small>` : '<span class="muted">never run</span>'}</div>
    <div class="acts"><button class="btn" data-act="lancer" data-id="${esc(t.id)}" aria-label="Run \u201c${esc(t.nom)}\u201d" ${indispo(bloque(t))}>Run</button>
      ${t.actif ? `<button class="btn ghost" data-act="${t.pause ? "reprendre" : "pause"}" data-id="${esc(t.id)}" aria-label="${t.pause ? "Resume" : "Pause"} \u201c${esc(t.nom)}\u201d">${t.pause ? "Resume" : "Pause"}</button>` : ""}</div></div>`;
}
const bloque = t => t.en_cours ? "Already running" : t.problemes?.length ? "Task file rejected: see the details" : t.attente ? `Waiting: ${t.attente}` : "";
function ligneMinuteur(m) {
  const res = m.en_cours ? pill("run", "Running") : !m.dernier ? pill("idle", "Never run") : m.resultat === "ok" ? pill("ok", "Succeeded") : pill("bad", `Failed (${m.resultat}${m.code && m.code !== "0" ? ", code " + m.code : ""})`);
  return `<div class="ligne l-grille"><div class="nom">${esc(m.nom)}<small title="${esc(m.commande)}">${esc(m.unite)}${m.active ? "" : " · disabled"}</small></div>
    <div class="cel">${esc(m.quand || "not scheduled")}</div><div class="cel">${prochainCell(m.prochain)}</div>
    <div class="cel">${res}<small>${m.dernier ? relatif(m.dernier) : ""}</small></div>
    <div class="acts"><button class="btn ghost" data-act="journal" data-unite="${esc(m.unite)}" data-nom="${esc(m.nom)}" data-commande="${esc(m.commande || "")}" aria-label="Log of \u201c${esc(m.nom)}\u201d">Log</button></div></div>`;
}

// ---- To review ---------------------------------------------------------------------------------------------------------
// Filters: one brick = one key of S.f, the value read on the draft and its label. Adding one = one line here.
const PLATEFORMES = {tiktok: "TikTok", facebook: "Facebook", instagram: "Instagram", youtube: "YouTube", linkedin: "LinkedIn", x: "X", telegram: "Telegram"};
const nomPlateforme = p => { const k = String(p || "").split(" ")[0].toLowerCase(); return PLATEFORMES[k] || (k ? k.charAt(0).toUpperCase() + k.slice(1) : "No platform"); };
const nomProjet = p => p ? p.split(/[-_]/).map(m => m.charAt(0).toUpperCase() + m.slice(1)).join(" ") : "No project";
const nomNature = n => { n = (S.etat.natures || {})[n] || n; return n ? n.charAt(0).toUpperCase() + n.slice(1) : "Other"; };
const BRIQUES_B = [
  {k: "bpr", nom: "Project", tous: "All projects", val: b => b.projet || "", lib: nomProjet, puces: true},
  {k: "bco", nom: "Account", tous: "All accounts", val: b => b.compte || "", lib: v => v || "No account"},
  {k: "bpf", nom: "Platform", tous: "All platforms", val: b => nomPlateforme(b.plateforme), lib: v => v},
  {k: "bna", nom: "Type", tous: "All types", val: b => nomNature(b.nature), lib: v => v},
  {k: "bta", nom: "Task", tous: "All tasks", val: b => b.nom || b.tache, lib: v => v},
];
const TRIS_B = {recents: "Newest first", anciens: "Oldest first"};
// chosen value: "" = all, otherwise "=" + value (an empty value, "No project", stays selectable)
const dansBrique = (br, b) => !S.f[br.k] || "=" + br.val(b) === S.f[br.k];
const duStatutB = (b, s = S.f.bst) => s === "tous" || b.statut === s;
const cherchableB = b => [titreB(b.titre), b.texte, b.contexte, b.compte, b.nom].join(" ").toLowerCase();
const chercheB = b => { const q = S.f.bq.trim().toLowerCase(); return !q || cherchableB(b).includes(q); };
// the drafts that pass every filter but `sauf`: the count each choice shows
const filtresB = (sauf = null, statut = S.f.bst) => S.etat.brouillons.filter(b => duStatutB(b, statut) && chercheB(b) && BRIQUES_B.every(br => br.k === sauf || dansBrique(br, b)));
function choixB(br) {
  const par = new Map();
  for (const b of filtresB(br.k)) par.set(br.val(b), (par.get(br.val(b)) || 0) + 1);
  if (S.f[br.k] && !par.has(S.f[br.k].slice(1))) par.set(S.f[br.k].slice(1), 0);   // the current choice stays visible, even at zero
  return [...par].sort((a, b) => b[1] - a[1] || br.lib(a[0]).localeCompare(br.lib(b[0])));
}
const itemsB = br => [{value: "", label: br.tous, hint: String(filtresB(br.k).length)}, ...choixB(br).map(([v, n]) => ({value: "=" + v, label: br.lib(v), hint: String(n)}))];
function aValider() {
  const f = S.f, liste = filtresB();
  if (f.btri === "anciens") liste.reverse();
  const n = s => filtresB(null, s).length;
  let h = titre("To review", "", "", "", "The texts prepared by the tasks (replies, messages, posts). Nothing is published without your approval.");
  h += `<details class="note"><summary>How approval works</summary>Approve marks the text as ready. A task that has its own sending script picks it up from there; otherwise “Copy” puts the text on the clipboard.</details>`;
  h += `<div class="filtres filtres-b"><div class="seg" role="group" aria-label="Status">${[["a_valider", "To review"], ["valide", "Approved"], ["publie", "Published"], ["rejete", "Rejected"], ["tous", "All"]].map(([v, l]) => `<button type="button" class="${f.bst === v ? "on" : ""}" data-f="bst" data-v="${v}" aria-pressed="${f.bst === v}">${l} (${n(v)})</button>`).join("")}</div>
    <input type="search" id="bq" placeholder="Search a name, a text…" aria-label="Search drafts" value="${esc(f.bq)}" enterkeyhint="search" autocomplete="off">`;
  for (const br of BRIQUES_B.filter(x => x.puces)) {
    const total = filtresB(br.k).length;
    if (!total && !f[br.k]) continue;
    h += `<div class="puces-f" role="group" aria-label="${br.nom}"><span class="lab">${br.nom}</span>${[["", br.tous, total], ...choixB(br).map(([v, c]) => ["=" + v, br.lib(v), c])].map(([v, l, c]) => `<button type="button" class="pf${f[br.k] === v ? " on" : ""}" data-f="${br.k}" data-v="${esc(v)}" aria-pressed="${f[br.k] === v}">${esc(l)}<span>${c}</span></button>`).join("")}</div>`;
  }
  h += `<div class="menus-f">${BRIQUES_B.filter(x => !x.puces).filter(br => f[br.k] || choixB(br).length > 1).map(br => `<button class="btn choix${f[br.k] ? " actif" : ""}" aria-haspopup="menu" aria-expanded="false" type="button" data-brique="${br.k}" aria-label="${br.nom}: ${esc(f[br.k] ? br.lib(f[br.k].slice(1)) : br.tous)}">${esc(f[br.k] ? br.lib(f[br.k].slice(1)) : br.tous)}</button>`).join("")}<button class="btn choix" aria-haspopup="menu" aria-expanded="false" type="button" data-brique="btri" aria-label="Sort: ${TRIS_B[f.btri]}" ${liste.length ? "" : "hidden"}>${TRIS_B[f.btri]}</button><span class="n" role="status">${plur(liste.length, "draft")}</span></div></div>`;
  const actifs = BRIQUES_B.filter(br => f[br.k]).map(br => `<button type="button" data-raz-b="${br.k}" aria-label="Remove filter ${br.nom}: ${esc(br.lib(f[br.k].slice(1)))}">${br.nom}: ${esc(br.lib(f[br.k].slice(1)))} ×</button>`);
  if (f.bq.trim()) actifs.push(`<button type="button" data-raz-b="bq" aria-label="Clear the search">“${esc(f.bq.trim())}” ×</button>`);
  if (actifs.length) h += `<div class="actifs">${actifs.join("")}<button type="button" data-raz-b="tout">Clear all</button></div>`;
  if (!liste.length) return h + `<div class="vide">${actifs.length ? `No drafts match these filters.<button type="button" class="btn" data-raz-b="tout">Clear all filters</button>` : f.bst === "a_valider" ? "Nothing to review. Tasks that produce drafts put them here." : "No drafts in this list."}</div>`;
  const groupes = new Map();
  for (const b of liste) { const k = `${b.tache}/${b.passage}`; if (!groupes.has(k)) groupes.set(k, []); groupes.get(k).push(b); }
  for (const [k, bs] of groupes) {
    h += `<div class="groupe-b"><div class="head"><h3><a href="#run/${esc(k)}">${esc(bs[0].nom || bs[0].tache)}</a></h3><span class="muted">${esc(nomProjet(bs[0].projet))} · ${quandDate(bs[0].date)}</span></div><div class="brouillons">${bs.map(carteBrouillon).join("")}</div></div>`;
  }
  return h;
}
// what goes out with the post: images, carousel pages, video (files of the run) ----
const urlMedia = (b, f) => `/api/media?tache=${encodeURIComponent(b.tache)}&p=${encodeURIComponent(b.passage)}&f=${encodeURIComponent(f)}`;
const estImage = f => /\.(jpe?g|png|webp|gif)$/i.test(f);
function mediasB(b) {
  if (!b.medias?.length) return "";
  const img = b.medias.filter(estImage), vid = b.medias.filter(f => /\.(mp4|webm)$/i.test(f)), pdf = b.medias.filter(f => /\.pdf$/i.test(f));
  const noms = [img.length ? pdf.length ? plur(img.length, "carousel slide") : plur(img.length, "image") : "", vid.length ? plur(vid.length, "video") : ""].filter(Boolean).join(", ");
  return `<div class="medias" data-medias="${esc([b.tache, b.passage, b.id].join("/"))}"><div class="medias-t"><span>Attached to the post: ${noms || plur(pdf.length, "document")}</span>${pdf.map(f => `<a href="${esc(urlMedia(b, f))}" target="_blank" rel="noopener">Open PDF ↗</a>`).join("")}</div>
    ${vid.map(f => `<video controls playsinline preload="metadata" src="${esc(urlMedia(b, f))}" aria-label="Video of the post"></video>`).join("")}
    ${img.length ? `<div class="bande">${img.map((f, i) => `<button type="button" data-voir="${i}" aria-label="Enlarge ${pdf.length ? "slide" : "image"} ${i + 1} of ${img.length}"><img src="${esc(urlMedia(b, f))}" alt="" loading="lazy"></button>`).join("")}</div>` : ""}</div>`;
}
function visionneuse(bouton) {
  const dlg = $("#dlg"), srcs = $$("img", bouton.closest(".bande")).map(i => i.src);
  let i = +bouton.dataset.voir;
  S.retourFocus = bouton;
  dlg.innerHTML = `<div class="dlg visio"><div class="haut"><h2 id="dlg-titre" role="status"></h2><button class="btn ghost" data-fermer aria-label="Close">✕</button></div><img alt="">${srcs.length > 1 ? `<div class="bas"><button class="btn" type="button" data-pas="-1">Previous</button><button class="btn" type="button" data-pas="1">Next</button></div>` : ""}</div>`;
  const aller = n => { i = Math.max(0, Math.min(srcs.length - 1, n)); $("img", dlg).src = srcs[i]; const l = `${i + 1} of ${srcs.length}`; $("#dlg-titre").textContent = l; $("img", dlg).alt = `Image ${l}`; $$("[data-pas]", dlg).forEach(b => { b.disabled = i + +b.dataset.pas < 0 || i + +b.dataset.pas >= srcs.length; }); };
  $$("[data-pas]", dlg).forEach(b => b.addEventListener("click", () => aller(i + +b.dataset.pas)));
  $(".visio", dlg).addEventListener("keydown", e => { if (e.key === "ArrowLeft") aller(i - 1); if (e.key === "ArrowRight") aller(i + 1); });
  aller(i); dlg.showModal();
}
function carteBrouillon(b) {
  const cle = `${b.tache}/${b.passage}/${b.id}`, texte = S.edits[cle] ?? b.texte, fige = b.statut === "publie";
  const modifie = texte !== b.propose;
  return `<article class="brouillon ${esc(b.statut)}" data-cle="${esc(cle)}"><div class="haut"><b>${esc(titreB(b.titre) || "Draft " + b.id)}</b>${b.nature ? `<span class="puce nature ${b.nature === "post" ? "" : /message/i.test(nomNature(b.nature)) ? "n-msg" : /repl/i.test(nomNature(b.nature)) ? "n-rep" : "n-com"}">${esc((S.etat.natures || {})[b.nature] || b.nature)}</span>` : ""}${b.plateforme ? `<span class="puce">${esc(b.plateforme)}</span>` : ""}${pill(...(b.arrete ? ["idle", "Conversation stopped"] : BST[b.statut] || BST.a_valider))}${lienExterne(b.lien) ? `<a href="${esc(b.lien)}" target="_blank" rel="noopener">Open ↗</a>` : ""}</div>
    ${mediasB(b)}${conversationB(b, texte, fige, modifie)}
    <div class="bas">${b.statut === "a_valider" ? `<button class="btn pri" data-b="valider">${b.aimer ? "Approve reply + like" : "Approve"}</button>${aimable(b) ? `<button class="btn" data-b="aimer_seul" title="Likes it and sends no reply">Like only</button>` : ""}<button class="btn bad" data-b="rejeter">Reject</button>${b.ref ? `<button class="btn" data-b="arreter" title="Rejects this draft and prepares nothing more for this comment thread or conversation">Stop conversation</button>` : ""}` : fige ? "" : `<button class="btn" data-b="remettre">Back to review</button>`}
      ${!fige && modifie && b.statut !== "a_valider" ? `<button class="btn" data-b="modifier">Save text</button>` : ""}
      <button class="btn ghost" data-b="copier">Copy</button>${modifie && !fige ? `<button class="btn ghost" data-b="initial">Restore proposed text</button>` : ""}
      <span class="info${trop(texte, b.limite) ? " trop" : ""}" data-limite="${b.limite || ""}">${compteB(texte, b.limite)}</span></div></article>`;
}
// ---- the exchange as bubbles: the draft's `fil` field ----
const aimable = b => !!b.aimable && b.statut !== "rejete";
const COEUR = '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M12 20.5s-7.5-4.6-9.3-9.2C1.5 8.2 3.4 4.5 7 4.5c2.1 0 3.6 1.2 5 3 1.4-1.8 2.9-3 5-3 3.6 0 5.5 3.7 4.3 6.8-1.8 4.6-9.3 9.2-9.3 9.2z"/></svg>';
function coeurB(b) {
  if (!aimable(b) && !b.aime) return "";
  const on = !!(b.aimer || b.aime), fini = b.aime || b.statut === "publie" || (b.statut === "valide" && b.sans_reponse);
  const titre = b.aime ? "Liked" : on ? (fini ? "Will be liked at the next send" : "Will be liked when approved: tap to cancel") : "Like this " + (/message/i.test(nomNature(b.nature)) ? "message" : "comment");
  return `<button type="button" class="coeur${on ? " on" : ""}${b.aime ? " fait" : ""}" ${fini ? "disabled" : `data-b="${on ? "ne_plus_aimer" : "aimer"}"`} aria-pressed="${on}" aria-label="${esc(titre)}" title="${esc(titre)}">${COEUR}<span>${b.aime ? "Liked" : on ? "Like" : "Like"}</span></button>`;
}
function bulle(m, derniere, b) {
  const tete = [m.de === "nous" ? "You" : m.auteur || "Them", m.date].filter(Boolean).join(" · ");
  const long = !derniere && m.texte.length > 280;
  return `<div class="bulle ${m.de === "nous" ? "nous" : "eux"}${derniere ? " cible" : ""}"><div class="qui">${esc(tete)}</div><div class="txt${long ? " replie" : ""}"${long ? ' role="button" tabindex="0" aria-expanded="false" title="Show the whole message"' : ""}><span class="c">${esc(m.texte)}</span></div>${derniere && b ? coeurB(b) : ""}</div>`;
}
// what the context says beyond the bubbles: the lines that only repeat a message of the thread are left out
function detailsB(b) {
  let c = b.contexte || "";
  const textes = b.fil.map(m => m.texte).filter(Boolean);
  for (const t of textes) if (t.includes("\n")) c = c.split(t).join("\u0000");
  const repete = l => /\u0000"?\s*$/.test(l) || textes.some(t => l.endsWith(t) || l.endsWith(`${t}"`));
  const reste = c.split("\n").filter(l => l !== "Conversation:" && !repete(l)).join("\n").split("\u0000").join("\u2026").trim();
  return reste ? `<details class="infos"><summary class="muted">Details</summary><blockquote>${esc(reste)}</blockquote></details>` : "";
}
function conversationB(b, texte, fige, modifie) {
  const sans = b.sans_reponse && b.statut !== "a_valider";
  const zone = `<div class="bulle nous reponse${sans ? " sans" : ""}"><label class="f"><span>${b.nature === "post" ? "Post text" : "Your reply"}${sans ? " (not sent: like only)" : b.statut === "a_valider" ? " (draft)" : ""}${modifie ? ", edited" : ""}</span><textarea data-texte rows="3" ${fige ? "readonly" : ""} aria-label="Draft text">${esc(texte)}</textarea></label></div>`;
  if (!b.fil?.length) return (b.contexte ? `<blockquote>${esc(b.contexte)}</blockquote>` : "") + coeurB(b) + zone;
  return `<div class="conv">${b.fil.map((m, i) => bulle(m, i === b.fil.length - 1, b)).join("")}${zone}</div>`
    + detailsB(b);
}
// length counted like a sending script (a single line); over the draft's limit, Approve is refused
const longueurB = t => t.split(/\s+/).filter(Boolean).join(" ").length;
const trop = (t, lim) => !!lim && longueurB(t) > lim;
const compteB = (t, lim) => lim ? `${longueurB(t)} / ${lim} characters${longueurB(t) > lim ? ", too long to approve" : ""}` : plur(t.length, "character");

// ---- History ---------------------------------------------------------------------------------------------------------
function historique() {
  const f = S.f, q = f.hq.trim().toLowerCase();
  const filtre = j => (f.hst === "tous" || (f.hst === "echecs" ? ["echec", "delai", "interrompu"].includes(j.statut) : j.statut === f.hst)) && (!q || (j.nom + " " + j.resume).toLowerCase().includes(q));
  const liste = S.etat.passages.filter(filtre);
  let h = titre("History", "", "", "", "Every run of a Routines task: duration, cost, result and log.");
  h += `<div class="filtres"><div class="seg" role="group">${[["tous", "All"], ["ok", "Succeeded"], ["echecs", "Failures"], ["en_cours", "Running"]].map(([v, l]) => `<button type="button" class="${f.hst === v ? "on" : ""}" data-f="hst" data-v="${v}" aria-pressed="${f.hst === v}">${l}</button>`).join("")}</div>
    <input type="search" id="hq" placeholder="Search tasks or results…" value="${esc(f.hq)}" aria-label="Search the history" enterkeyhint="search" autocomplete="off"><span class="n" role="status" title="The latest 300 runs, plus every failure of the last 7 days">${f.hst === "tous" && !q && liste.length > 300 ? `latest 300 runs + ${plur(liste.length - 300, "older failure")}` : plur(liste.length, "run")}</span></div>`;
  if (!liste.length) return h + `<div class="vide">${S.etat.passages.length ? "No runs match." : "No runs yet: run a task from the Schedule."}</div>`;
  h += `<div class="lignes"><div class="ligne entete l-pass"><div>Task</div><div>Start</div><div>Duration</div><div>Cost</div><div>Status</div></div>${liste.slice(0, f.hn).map(lignePassage).join("")}</div>`;
  if (liste.length > f.hn) h += `<div style="text-align:center;margin-top:14px"><button class="btn" data-act="plus">Show 50 more (${liste.length - f.hn} remaining)</button></div>`;
  return h;
}

// ---- One task -----------------------------------------------------------------------------------------------------------
async function tache(id) {
  const [d, mo] = await Promise.all([api(`/api/tache?id=${encodeURIComponent(id)}`), moteurs().catch(() => null)]);
  const t = d.fiche, vue = S.etat.taches.find(x => x.id === id) || {};
  const etat = d.problemes.length ? pill("bad", "Task file rejected") : vue.en_cours ? pill("run", "Running") : d.pause ? pill("idle", "Paused") : !t.actif ? pill("idle", t.attente ? "Waiting" : "Inactive") : pill("ok", "Active");
  let h = titre(t.nom, `${etat} ${esc(t.description || "")}`,
    `<button class="btn pri" data-act="lancer" data-id="${esc(id)}" ${indispo(bloque({...vue, problemes: d.problemes, attente: t.attente}))}>Run now</button>${t.actif ? `<button class="btn" data-act="${d.pause ? "reprendre" : "pause"}" data-id="${esc(id)}">${d.pause ? "Resume" : "Pause"}</button>` : ""}`,
    `<a href="#schedule">Schedule</a> › ${esc(t.nom)}`);
  if (d.problemes.length) h += `<div class="alertes"><div class="alerte grave"><div class="ic">×</div><div><b>This task file is not run by the schedule</b><div class="det">${esc(d.problemes.join(" ; "))}</div></div></div></div>`;
  if (t.attente) h += `<div class="alertes" style="margin-top:10px"><div class="alerte attention"><div class="ic">!</div><div><b>Waiting</b><div class="det">${esc(t.attente)}</div></div></div></div>`;
  const champ = (l, v, s = "", cls = "") => `<div class="champ ${cls}"><div class="l">${l}</div><div class="v">${v}${s ? `<small>${s}</small>` : ""}</div></div>`;
  h += `<section><div class="grille deux">
    ${champ("When", esc(vue.quand_texte || t.quand || "not scheduled"), esc(t.quand || ""))}
    ${champ("Next runs", d.prochains.length && t.actif && !d.pause ? d.prochains.map(p => esc(quandDate(p))).join("<br>") : esc(d.pause ? "paused" : !t.actif ? "inactive" : "none planned"))}
    ${champ("Engine", esc(vue.moteur_texte || libMoteur(mo, t.moteur)), t.moteur === "browser-agents" ? esc(`profile ${t.profil || "?"}${Array.isArray(t.sites) && t.sites.length ? " · " + t.sites.join(", ") : ""}`) : "")}
    ${champ("Project", esc(t.projet || "none"), esc(t.dossier || ""))}
    ${champ("Output", esc({resultat: "A result to read", brouillons: "Drafts to review"}[t.sortie] || t.sortie))}
    ${champ("Telegram", esc({echec: "Only on failure", toujours: "Every run", jamais: "Never"}[t.notifier] || t.notifier), "drafts to review are always reported")}
    ${champ("Time limit", `${esc(t.delai_max)} min`)}
    ${champ("Task file", `<code title="edit it in the repository, then run \u201croutines.py appliquer\u201d">taches/${esc(id)}.toml</code>`, "", "large")}</div></section>`;
  if (t.consigne) h += `<section><div class="head"><h2>Instructions</h2></div><pre class="texte">${esc(t.consigne)}</pre></section>`;
  if (t.commande) h += `<section><div class="head"><h2>Command</h2></div><pre class="texte">${esc(Array.isArray(t.commande) ? t.commande.join(" ") : t.commande)}</pre></section>`;
  h += `<section><div class="head"><h2>Runs<span class="compte-n">${d.passages.length}</span></h2></div>${d.passages.length ? `<div class="lignes">${d.passages.map(lignePassage).join("")}</div>` : '<div class="vide">Never run.</div>'}</section>`;
  return h;
}

// ---- One run ----------------------------------------------------------------------------------------------------------
async function passageVue(id, p) {
  const j = await api(`/api/passage?tache=${encodeURIComponent(id)}&p=${encodeURIComponent(p)}`);
  let h = titre(j.nom, `${statutJ(j)} ${quandDate(j.debut)} · ${j.statut === "en_cours" ? `for ${duree(Math.round(Date.now() / 1000 - j.debut))}` : duree(j.duree)}${j.cout == null ? "" : ` · ${cout(j, true)}`}`,
    `<button class="btn" data-act="lancer" data-id="${esc(id)}" ${indispo(j.statut === "en_cours" ? "Already running" : "")}>Run again</button><a class="btn ghost" href="#task/${esc(id)}">The task</a>`,
    `<a href="#history">History</a> › <a href="#task/${esc(id)}">${esc(j.nom)}</a> › ${esc(quandDate(j.debut))}`);
  if (fixe(j)) h += `<div class="alertes"><div class="alerte ok"><div class="ic">✓</div><div><b>${esc(texteFixe(j))}</b><div class="det">This run ${esc((STATUTS[j.statut] || [, j.statut])[1].toLowerCase())}: ${esc(j.explication || j.resume || "see the log")}</div></div><div class="cs"><a class="btn" href="#run/${esc(j.tache)}/${esc(j.regle_par.passage)}">View the run that worked</a></div></div></div>`;
  else if (j.resume && j.statut !== "ok") h += `<div class="alertes"><div class="alerte ${j.statut === "en_cours" || j.statut === "limite" ? "info" : "grave"}"><div class="ic">${j.statut === "en_cours" ? "…" : j.statut === "limite" ? "i" : "×"}</div><div><b>${esc((STATUTS[j.statut] || [, j.statut])[1])}</b><div class="det">${esc(j.explication || j.resume)}</div></div></div></div>`;
  if (lienExterne(j.lien)) h += `<p><a href="${esc(j.lien)}" target="_blank" rel="noopener">Open the task in browser-agents ↗</a></p>`;
  h += `<section><div class="head"><h2>Result</h2></div>${j.resultat ? `<div class="md">${md(j.resultat)}</div>` : `<div class="vide">${j.statut === "en_cours" ? "No result yet." : "No result written."}</div>`}</section>`;
  if (j.brouillons?.length) h += `<section><div class="head"><h2>Drafts<span class="compte-n">${j.brouillons.length}</span></h2></div><div class="brouillons">${j.brouillons.map(b => carteBrouillon({...b, tache: id, passage: p, nom: j.nom})).join("")}</div></section>`;
  h += `<section><details class="pli" ${j.statut !== "ok" ? "open" : ""}><summary>Run log${j.journal_coupe ? " (last part only)" : ""}</summary><pre class="texte">${esc(j.journal || "empty")}</pre></details></section>`;
  return h;
}

// ---- Settings ------------------------------------------------------------------------------------------------------------
async function reglages() {
  const mo = await moteurs(), r = mo.reglages;
  let h = titre("Settings", "", "", "", "The AI engines used by the routines: your Claude subscription or the local model first, OpenRouter as a last resort.");
  h += `<section><div class="grille">
    <div class="champ" title="A short answer, no tools."><div class="l">Read \u201cNew task\u201d sentences with</div><button class="btn choix" aria-haspopup="menu" aria-expanded="false" data-menu="lecture">${esc(libMoteur(mo, r.lecture))}</button></div>
    <div class="champ" title="Can be changed task by task."><div class="l">Engine for new tasks (when the sentence names none)</div><button class="btn choix" aria-haspopup="menu" aria-expanded="false" data-menu="moteur_defaut">${esc(libMoteur(mo, r.moteur_defaut || "agy-carbon"))}</button></div>
    <div class="champ" title="Failures and drafts to review; \u201cevery run\u201d is set per task."><div class="l">Notifications</div><div class="v">${S.etat.telegram ? "Telegram" : "Not connected"}</div></div>
    <div class="champ"><div class="l">Local models</div><div class="v">${mo.moteurs.filter(m => m.famille === "local").map(m => `<span title="${esc(m.libelle)}">${esc(m.libelle.replace(/ \(local\)$/, "").split(/[(,:]/)[0].trim())}</span> <span class="muted">(${m.charge ? "loaded" : "loaded on demand"})</span>`).join("<br>") || "llama-swap is not responding"}<small>${esc(r.local_url)}</small></div></div></div></section>`;
  const liens = S.etat.liens || [];
  if (liens.length) h += `<section class="hors-hub"><div class="head"><h2>Other tools</h2></div><div class="lignes">${liens.map(l => `<a class="ligne l-outil" href="${esc(l.url)}" target="_blank" rel="noopener"><div class="nom">${esc(l.nom)}</div><div class="cel">${esc(l.detail || "")}</div><div></div><div></div><div>↗</div></a>`).join("")}</div></section>`;
  return h;
}

// ---- new task --------------------------------------------------------------------------------------------------------
async function nouvelle(phraseInitiale = "") {
  const dlg = $("#dlg"), mo = await moteurs().catch(() => null);
  S.retourFocus = document.activeElement;
  dlg.innerHTML = `<form class="dlg" method="dialog" id="f-phrase"><div class="haut"><h2 id="dlg-titre">New task</h2><button class="btn ghost" type="button" data-fermer aria-label="Close">✕</button></div>
    <label class="f"><span>Describe the task in one sentence</span><textarea id="phrase" rows="4" maxlength="4000" aria-describedby="phrase-err" placeholder="E.g. every Monday at 10:30, summarise the channel stats collected in the morning and notify me on Telegram">${esc(phraseInitiale)}</textarea></label>
    <div class="erreur" id="phrase-err" role="alert"></div>
    <div class="aide">Read by ${esc(mo ? libMoteur(mo, mo.reglages.lecture) : "the engine chosen in Settings")}: nothing is created until you click \u201cCreate\u201d.</div>
    <div class="bas"><button class="btn ghost" type="button" data-main>Fill in manually</button><button class="btn" type="button" data-fermer>Cancel</button><button class="btn pri" type="submit" id="comprendre">Continue</button></div></form>`;
  dlg.showModal();
  $("#phrase").focus();
  $("#f-phrase").addEventListener("submit", async e => {
    e.preventDefault();
    const ph = $("#phrase").value.trim(), b = $("#comprendre"), err = $("#phrase-err");
    if (!ph) { err.textContent = "Describe the task first."; $("#phrase").setAttribute("aria-invalid", "true"); return; }
    b.disabled = true; b.innerHTML = '<span class="rond"></span> Reading…'; err.textContent = "";
    try { const r = await api("/api/phrase", {phrase: ph}); formulaire(r.fiche, r.avertissements, ph, r); }
    catch (x) { err.textContent = x.message; b.disabled = false; b.textContent = "Continue"; }
  });
  $("[data-main]", dlg).addEventListener("click", async () => {
    const m = await moteurs().catch(() => ({reglages: {}}));
    formulaire({nom: "", quand: "", moteur: m.reglages.moteur_defaut || "agy-carbon", consigne: "", sortie: "resultat", notifier: "echec", delai_max: 30}, [], $("#phrase").value);
  });
}
async function formulaire(fiche, avert, ph, lu) {
  const dlg = $("#dlg"), mo = await moteurs();
  const F = {...fiche};
  const seg = (cle, opts) => `<div class="seg" role="group">${opts.map(([v, l]) => `<button type="button" class="${F[cle] === v ? "on" : ""}" data-seg="${cle}" data-v="${v}" aria-pressed="${F[cle] === v}">${l}</button>`).join("")}</div>`;
  const rendre = () => {
    const agents = F.moteur === "browser-agents";
    dlg.innerHTML = `<form class="dlg" method="dialog" id="f-fiche"><div class="haut"><h2 id="dlg-titre">Check the task</h2><button class="btn ghost" type="button" data-fermer aria-label="Close">✕</button></div>
      ${lu ? `<div class="aide">Read by ${esc(lu.lu_par)} in ${(lu.ms / 1000).toFixed(1)} s. Fix anything that looks wrong.</div>` : ""}
      ${avert.length ? `<div class="avert">${avert.map(a => `<div>${esc(a)}</div>`).join("")}</div>` : ""}
      <div class="form">
        <label class="f"><span>Name</span><input type="text" id="c-nom" value="${esc(F.nom)}" maxlength="80" required autocomplete="off"></label>
        <label class="f"><span>When</span><input type="text" id="c-quand" value="${esc(F.quand)}" placeholder="Mon *-*-* 10:30 (Monday 10:30)" aria-describedby="c-quand-txt" autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false"><small class="aide" id="c-quand-txt" role="status"></small></label>
        <div class="f"><span class="muted" style="font-size:13px;font-weight:500">Engine</span><button class="btn choix" aria-haspopup="menu" aria-expanded="false" type="button" data-menu="f-moteur">${esc(libMoteur(mo, F.moteur))}</button></div>
        <div class="f"><span class="muted" style="font-size:13px;font-weight:500">Project</span><button class="btn choix" aria-haspopup="menu" aria-expanded="false" type="button" data-menu="f-projet">${esc(F.projet || "None")}</button></div>
        ${agents ? `<div class="f"><span class="muted" style="font-size:13px;font-weight:500">browser-agents profile</span><button class="btn choix" aria-haspopup="menu" aria-expanded="false" type="button" data-menu="f-profil">${esc(F.profil || "Choose a profile")}</button></div>
          <label class="f"><span>Allowed sites (optional)</span><input type="text" id="c-sites" value="${esc((F.sites || []).join(", "))}" placeholder="tiktok.com, youtube.com" autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false"></label>` : ""}
        <label class="f large"><span>Instructions</span><textarea id="c-consigne" rows="5">${esc(F.consigne)}</textarea></label>
        <div class="f large"><span class="muted" style="font-size:13px;font-weight:500">What the task produces</span>${seg("sortie", [["resultat", "A result to read"], ["brouillons", "Drafts to review"]])}</div>
        <div class="f large"><span class="muted" style="font-size:13px;font-weight:500">Notify me on Telegram</span>${seg("notifier", [["echec", "On failure"], ["toujours", "Every run"], ["jamais", "Never"]])}</div>
        <label class="f"><span>Time limit (minutes)</span><input type="number" id="c-delai" min="1" max="600" inputmode="numeric" value="${esc(F.delai_max || 30)}"></label>
      </div>
      <div class="erreur" id="fiche-err" role="alert"></div>
      <div class="bas">${ph ? '<button class="btn ghost" type="button" data-corriger>Edit the sentence</button>' : ""}<button class="btn" type="button" data-fermer>Cancel</button><button class="btn pri" type="submit" id="creer">Create</button></div></form>`;
    const q = $("#c-quand"), txt = $("#c-quand-txt");
    const lireQuand = async () => {
      if (!q.value.trim()) { txt.textContent = "E.g. Mon *-*-* 10:30 (Monday 10:30), *-*-* 08:00 (every day at 08:00)"; return; }
      try { const r = await api(`/api/quand?q=${encodeURIComponent(q.value)}`); txt.textContent = `${r.texte} · next: ${r.prochains.map(p => quandDate(p)).join(", ")}`; q.removeAttribute("aria-invalid"); }
      catch (e) { txt.textContent = e.message; q.setAttribute("aria-invalid", "true"); }
    };
    q.addEventListener("input", () => { clearTimeout(lireQuand.t); lireQuand.t = setTimeout(lireQuand, 350); });
    lireQuand();
    const garder = () => {
      F.nom = $("#c-nom").value; F.quand = q.value; F.consigne = $("#c-consigne").value; F.delai_max = parseInt($("#c-delai").value, 10) || 30;
      if ($("#c-sites")) F.sites = $("#c-sites").value.split(/[\s,]+/).filter(Boolean);
    };
    $$("[data-seg]", dlg).forEach(b => b.addEventListener("click", () => { garder(); F[b.dataset.seg] = b.dataset.v; rendre(); }));
    $("[data-menu=f-moteur]", dlg).addEventListener("click", e => menu(e.currentTarget, itemsMoteurs(mo, true), v => { garder(); F.moteur = v; rendre(); $("[data-menu=f-moteur]", dlg).focus(); }, {valeur: F.moteur}));
    $("[data-menu=f-projet]", dlg).addEventListener("click", e => menu(e.currentTarget, [{value: "", label: "None"}, ...mo.projets.map(p => ({value: p, label: p, groupe: p.split("/")[0]}))], v => { garder(); F.projet = v; rendre(); $("[data-menu=f-projet]", dlg).focus(); }, {filtre: true, valeur: F.projet || ""}));
    $("[data-menu=f-profil]", dlg)?.addEventListener("click", e => menu(e.currentTarget, mo.profils.map(p => ({value: p, label: p})), v => { garder(); F.profil = v; rendre(); $("[data-menu=f-profil]", dlg).focus(); }, {filtre: mo.profils.length > 8, valeur: F.profil}));
    $("[data-corriger]", dlg)?.addEventListener("click", () => nouvelle(ph));
    $("#f-fiche").addEventListener("submit", async e => {
      e.preventDefault(); garder();
      const b = $("#creer"), err = $("#fiche-err");
      b.disabled = true; b.innerHTML = '<span class="rond"></span> Creating…'; err.textContent = "";
      const envoi = {nom: F.nom, quand: F.quand, moteur: F.moteur, consigne: F.consigne, projet: F.projet || "", sortie: F.sortie, notifier: F.notifier, delai_max: F.delai_max};
      if (F.moteur === "browser-agents") { envoi.profil = F.profil || ""; envoi.sites = F.sites || []; }
      try {
        const r = await api("/api/creer", {fiche: envoi});
        dlg.close(); toast(`Task \u201c${F.nom}\u201d created and scheduled`);
        await charger(true); location.hash = `#task/${r.id}`; router();
      } catch (x) { err.textContent = x.message; b.disabled = false; b.textContent = "Create"; }
    });
  };
  rendre();
  if (!tactile()) $("#c-nom").focus(); else $("[data-fermer]", dlg)?.focus({preventScroll: true});
}

// ---- actions -----------------------------------------------------------------------------------------------------------
function brancher(vue) {
  $$("[data-href]", vue).forEach(el => el.addEventListener("click", e => { if (!e.target.closest("button,a")) location.hash = el.dataset.href; }));
  $$("[data-f]", vue).forEach(b => b.addEventListener("click", () => { S.f[b.dataset.f] = b.dataset.v; Promise.resolve(router()).then(() => $$("[data-f]").find(x => x.dataset.f === b.dataset.f && x.dataset.v === b.dataset.v)?.focus()); }));
  $$(".bulle .txt.replie", vue).forEach(t => { const ouvrir = () => { t.classList.toggle("ouvert"); t.setAttribute("aria-expanded", t.classList.contains("ouvert")); };
    t.addEventListener("click", ouvrir); t.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); ouvrir(); } }); });
  $$("[data-raz-b]", vue).forEach(b => b.addEventListener("click", () => {
    const k = b.dataset.razB;
    for (const c of k === "tout" ? ["bq", ...BRIQUES_B.map(br => br.k)] : [k]) S.f[c] = "";
    router().then(() => $("[data-f=bpr]")?.focus());
  }));
  $$("[data-brique]", vue).forEach(b => b.addEventListener("click", () => {
    const k = b.dataset.brique, br = BRIQUES_B.find(x => x.k === k);
    menu(b, br ? itemsB(br) : Object.entries(TRIS_B).map(([value, label]) => ({value, label})),
      v => { S.f[k] = v; router().then(() => $(`[data-brique=${k}]`)?.focus()); }, {valeur: S.f[k], filtre: !!br && choixB(br).length > 10});
  }));
  $$("[data-filtre-echecs]", vue).forEach(a => a.addEventListener("click", () => { S.f.hst = "echecs"; }));
  $$("[data-raz]", vue).forEach(b => b.addEventListener("click", () => {
    const k = b.dataset.raz;
    if (k === "tout") Object.assign(S.f, {src: "toutes", etat: "toutes", ia: "toutes", q: ""}); else S.f[k] = k === "q" ? "" : "toutes";
    router();
  }));
  for (const [id, cle] of [["q", "q"], ["hq", "hq"], ["bq", "bq"]]) {
    const c = $("#" + id, vue);
    if (c) c.addEventListener("input", () => { clearTimeout(c.t); c.t = setTimeout(() => { S.f[cle] = c.value; const pos = c.selectionStart; router().then(() => { const n = $("#" + id); n?.focus(); n?.setSelectionRange(pos, pos); }); }, 200); });
  }
  $$("[data-menu=lecture],[data-menu=moteur_defaut]", vue).forEach(b => b.addEventListener("click", async () => {
    const mo = await moteurs(), k = b.dataset.menu;
    menu(b, itemsMoteurs(mo, false), async v => {
      try { await api("/api/reglages", {[k]: v}); S.moteurs = null; toast("Setting saved"); router(); } catch (e) { toast(e.message, true); }
    }, {valeur: mo.reglages[k]});
  }));
  $$("textarea[data-texte]", vue).forEach(t => {
    const auto = () => { t.style.height = "auto"; t.style.height = Math.min(420, t.scrollHeight + 2) + "px"; };
    auto();
    t.addEventListener("input", () => { auto(); const a = t.closest("[data-cle]"); S.edits[a.dataset.cle] = t.value; const i = $(".info", a), lim = +i.dataset.limite || 0; i.textContent = compteB(t.value, lim); i.classList.toggle("trop", trop(t.value, lim)); });
  });
}
document.addEventListener("click", async e => {
  const voir = e.target.closest("[data-voir]");
  if (voir) return visionneuse(voir);
  const b = e.target.closest("[data-act],[data-b],[data-fermer]");
  if (!b) return;
  if (b.matches("[data-fermer]")) { $("#dlg").close(); return; }
  if (b.getAttribute("aria-disabled") === "true") { toast(b.dataset.raison || "Unavailable right now"); return; }
  if (b.dataset.b) return actionBrouillon(b);
  const act = b.dataset.act, id = b.dataset.id;
  if (act === "recharger" || act === "actualiser") { b.disabled = true; await charger(true); router(); return; }
  if (act === "nouvelle") return nouvelle();
  if (act === "plus") { S.f.hn += 50; return router(); }
  if (act === "journal") {
    const dlg = $("#dlg"); S.retourFocus = b;
    dlg.innerHTML = `<div class="dlg"><div class="haut"><h2 id="dlg-titre">${esc(b.dataset.nom)}</h2><button class="btn ghost" data-fermer aria-label="Close">✕</button></div><div class="aide">${esc(b.dataset.unite)} · last 300 lines${b.dataset.commande ? `<br>Command: <code>${esc(b.dataset.commande)}</code>` : ""}</div><pre class="texte">Loading…</pre></div>`;
    dlg.showModal();
    try { $("pre", dlg).textContent = (await api(`/api/journal?unite=${encodeURIComponent(b.dataset.unite)}`)).journal; } catch (x) { $("pre", dlg).textContent = x.message; }
    return;
  }
  if (act === "lancer" && tactile() && b.dataset.confirme !== "1") {
    // on touch, "Run" starts a real agent: a second tap confirms (a sliding finger starts nothing)
    const nom = b.getAttribute("aria-label");
    b.dataset.libelle = b.innerHTML; b.dataset.confirme = "1"; b.dataset.depuis = Date.now(); b.classList.add("confirme"); b.textContent = "Confirm";
    if (nom) { b.dataset.nom = nom; b.setAttribute("aria-label", nom.replace(/^Run/, "Confirm running")); }
    toast("Tap \u201cConfirm\u201d to run the task");
    b.t = setTimeout(() => { annulerConfirmation(b); b.innerHTML = b.dataset.libelle || b.innerHTML; delete b.dataset.libelle; }, 4000);
    return;
  }
  if (act === "lancer" && b.dataset.confirme === "1" && Date.now() - Number(b.dataset.depuis || 0) < 600) return;   // double tap
  if (act === "masquer") {
    const tous = async oui => { for (const passage of b.dataset.p.split(",")) await api("/api/alerte", {tache: id, passage, masquer: oui}); }, nom = b.closest(".alerte")?.querySelector("b")?.textContent || "Alert";
    b.disabled = true;
    try {
      await tous(true);
      toast(`Hidden: ${nom}`, false, async () => {
        try { await tous(false); toast("Alert restored"); await charger(); router(); }
        catch (x) { toast(x.message, true); }
      });
      await charger(); router();
    } catch (x) { toast(x.message, true); b.disabled = false; }
    return;
  }
  if (["lancer", "pause", "reprendre", "hermes-pause", "hermes-reprendre"].includes(act)) {
    clearTimeout(b.t);
    const avant = b.dataset.libelle || b.innerHTML;
    annulerConfirmation(b); delete b.dataset.libelle;
    b.disabled = true; b.innerHTML = '<span class="rond"></span>';
    try {
      if (act === "lancer") { await api("/api/lancer", {id}); toast("Started: the run appears in a few seconds"); }
      else if (act.startsWith("hermes-")) {
        const pause = act === "hermes-pause";
        await api("/api/hermes/pause", {id, pause});
        toast(pause ? "Hermes job paused" : "Hermes job resumed");
      } else {
        await api("/api/pause", {id, pause: act === "pause"});
        toast(act === "pause" ? "Paused: the schedule no longer runs it" : "Resumed: scheduled again");
      }
      setTimeout(async () => { await charger(); router(true); }, act === "lancer" ? 1500 : 200);
    } catch (x) { toast(x.message, true); b.disabled = false; b.innerHTML = avant; }
  }
});
function annulerConfirmation(b) {
  delete b.dataset.confirme; delete b.dataset.depuis; b.classList.remove("confirme");
  if (b.dataset.nom) { b.setAttribute("aria-label", b.dataset.nom); delete b.dataset.nom; }
}
async function actionBrouillon(b) {
  const carte = b.closest("[data-cle]"), [tache, passage, id] = carte.dataset.cle.split("/"), t = $("textarea", carte), action = b.dataset.b;
  if (action === "copier") { try { await navigator.clipboard.writeText(t.value); toast("Copied"); } catch { t.select(); toast("Text selected: copy it with Ctrl+C or your phone's menu"); } return; }
  if (action === "initial") {
    const br = S.etat.brouillons.find(x => `${x.tache}/${x.passage}/${x.id}` === carte.dataset.cle);
    if (br) { t.value = br.propose; S.edits[carte.dataset.cle] = br.propose; t.dispatchEvent(new Event("input")); }
    return;
  }
  if (action === "aimer" || action === "ne_plus_aimer") {   // the like: nothing else changes (the typed text stays)
    try { await api("/api/brouillon", {tache, passage, id, action}); await charger(); router(); }
    catch (x) { toast(x.message, true); b.disabled = false; }
    return;
  }
  b.disabled = true;
  try {
    await api("/api/brouillon", {tache, passage, id, action, texte: t.value});
    delete S.edits[carte.dataset.cle];
    const titre = $(".haut b", carte)?.textContent || "Draft";
    const defaire = ["valider", "aimer_seul", "rejeter", "arreter"].includes(action) ? async () => {
      try { await api("/api/brouillon", {tache, passage, id, action: "remettre"}); toast(`\u201c${titre}\u201d back to review`); await charger(); router(); }
      catch (x) { toast(x.message, true); }
    } : null;
    toast(`${{valider: "Approved", aimer_seul: "Approved as a like only", rejeter: "Rejected", arreter: "Conversation stopped, nothing more will be prepared for it", remettre: "Back to review", modifier: "Text saved"}[action]}: ${titre}`, false, defaire);
    await charger(); router();
  } catch (x) { toast(x.message, true); b.disabled = false; }
}
$("#dlg").addEventListener("close", () => { fermerMenu(); S.retourFocus?.focus?.(); });
$("#dlg").addEventListener("keydown", e => { if (e.key === "Escape" && menu.ouvert) { e.preventDefault(); fermerMenu(); } });
$("#nouvelle").addEventListener("click", () => nouvelle());
$("#theme").addEventListener("click", () => {
  const sombre = matchMedia("(prefers-color-scheme: dark)").matches, cur = document.documentElement.dataset.theme || (sombre ? "dark" : "light");
  const t = cur === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = t;
  try { localStorage.setItem("routines-theme", t); } catch {}
  window.couleurBarre?.();
});
// phone keyboard: the window height drops while a field has focus (interactive-widget=resizes-content)
const ecran = {h: innerHeight, l: innerWidth};
function suivreClavier() {
  if (innerWidth !== ecran.l) { ecran.l = innerWidth; ecran.h = innerHeight; }   // rotation: new reference
  ecran.h = Math.max(ecran.h, innerHeight);
  const champ = /^(INPUT|TEXTAREA)$/.test(document.activeElement?.tagName || "");
  document.documentElement.classList.toggle("clavier", champ && innerHeight < ecran.h - 150);
}
addEventListener("resize", suivreClavier);
document.addEventListener("focusout", () => setTimeout(suivreClavier, 0));
// open menu: repositioned when the screen changes (phone keyboard, rotation) or when scrolling under it
addEventListener("resize", () => menu.placer?.());
window.visualViewport?.addEventListener("resize", () => menu.placer?.());
document.addEventListener("scroll", e => { if (menu.ouvert && !menu.ouvert.contains(e.target)) menu.placer?.(); }, true);
addEventListener("hashchange", () => { if (rediriger()) return; fermerMenu(); router(); $("#vue").focus({preventScroll: true}); scrollTo(0, 0); });
addEventListener("focus", async () => { await charger(); router(true); });
setInterval(async () => { if (document.visibilityState === "visible") { await charger(); router(true); } }, 10000);
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
(async () => { await charger(); router(); })();
