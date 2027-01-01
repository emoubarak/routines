// Routines: the page. Views: #today, #schedule, #to-review, #history, #task/<id>, #run/<id>/<timestamp>, #settings.
"use strict";
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const S = {state: null, engines: null, f: {src: "all", state: "all", ai: "all", q: "", dStatus: "a_valider", dProject: "", dAccount: "", dPlatform: "", dKind: "", dTask: "", dSearch: "", dSort: "newest", hStatus: "all", hSearch: "", hCount: 50}, edits: {}};
const ICONS = {
  up: '<path d="m18 15-6-6-6 6"/>',
  down: '<path d="m6 9 6 6 6-6"/>',
  today: '<path d="M3 12h4l3-8 4 16 3-8h4"/>',
  schedule: '<rect x="3" y="4" width="18" height="17" rx="3"/><path d="M3 9h18M8 2v4M16 2v4"/>',
  "to-review": '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13 7l4 4"/>',
  history: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  repairs: '<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/>',
  settings: '<path d="M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1"/><circle cx="15" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="17" cy="18" r="2"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  x: '<path d="M18 6 6 18M6 6l12 12"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  alert: '<path d="M12 9v4M12 17h.01M10.3 4.2 2.6 17.6A2 2 0 0 0 4.3 20.6h15.4a2 2 0 0 0 1.7-3L13.7 4.2a2 2 0 0 0-3.4 0Z"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>',
  xcircle: '<circle cx="12" cy="12" r="9"/><path d="m15 9-6 6M9 9l6 6"/>',
  checkcircle: '<circle cx="12" cy="12" r="9"/><path d="m8.5 12.5 2.3 2.3 4.7-5"/>',
  ext: '<path d="M7 17 17 7M7 7h10v10"/>',
  chev: '<path d="m6 9 6 6 6-6"/>',
  chevr: '<path d="m9 18 6-6-6-6"/>',
  copy: '<rect x="9" y="9" width="12" height="12" rx="2.5"/><path d="M5 15V6.5A2.5 2.5 0 0 1 7.5 4H15"/>',
  refresh: '<path d="M20 11a8 8 0 1 0-2.3 6M20 4v7h-7"/>',
  more: '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
  play: '<path d="M7 5v14l12-7Z"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
};
const FAILURES = ["echec", "delai", "interrompu"];
const STATUSES = {ok: ["ok", "Succeeded"], echec: ["bad", "Failed"], delai: ["bad", "Timed out"], interrompu: ["warn", "Interrupted"],
  en_cours: ["run", "Running"], limite: ["warn", "Waiting for Claude limit"]};
const DRAFT_PILLS = {a_valider: ["warn", "To review"], valide: ["ok", "Approved"], rejete: ["idle", "Rejected"], publie: ["run", "Published"]};
const draftTitle = t => String(t || "");
const STARTED_BY = {reparation: "by the agent that fixed it", minuteur: "by the schedule", page: "from the page", terminal: "from the terminal", reessai: "as a retry", rattrapage: "as a catch-up"};
// ---- helpers --------------------------------------------------------------------------------------------------
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const ic = (n, t = 16) => `<svg class="i" width="${t}" height="${t}" viewBox="0 0 24 24" aria-hidden="true">${ICONS[n] || ""}</svg>`;
const pill = (cls, txt) => `<span class="pill ${cls}">${esc(txt)}</span>`;
const status = s => pill(...(STATUSES[s] || ["idle", s || "unknown"]));
const alertIcon = n => `<div class="ic">${ic(n)}</div>`;
// Failure settled since (a later run succeeded): shown as "Fixed", not "Failed"
const fixed = j => j.settled === "resolu" && j.settled_by;
const OLD_VIEWS = {aujourdhui: "today", planning: "schedule", "a-valider": "to-review", historique: "history", tache: "task",
  passage: "run", reglages: "settings"};
function redirect() {
  const [v, ...rest] = location.hash.slice(1).split("/");
  if (Object.hasOwn(OLD_VIEWS, v)) { location.replace("#" + [OLD_VIEWS[v], ...rest].join("/")); return true; }
  return false;
}
redirect();
const fixedText = j => `Fixed: ${j.settled_by.by === "reparation" ? "repaired by the agent, " : ""}run of ${dateText(j.settled_by.started)} succeeded`;
const runStatus = j => fixed(j) ? `<span class="pill ok" title="${esc(fixedText(j))}">Fixed</span>` : status(j.status);
const plur = (n, word, plural = word + "s") => `${n} ${n === 1 ? word : plural}`;
const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"], MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function dateText(ts, short) {
  if (!ts) return "unknown date";
  const d = new Date(ts * 1000), now = new Date();
  const h = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  const today0 = new Date(now.getFullYear(), now.getMonth(), now.getDate()), day0 = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  const gap = Math.round((day0 - today0) / 86400000);
  if (gap === 0) return `today ${h}`;
  if (gap === 1) return `tomorrow ${h}`;
  if (gap === -1) return `yesterday ${h}`;
  const date = `${DAYS[d.getDay()]} ${d.getDate()} ${MONTHS[d.getMonth()]}`;
  return short ? date : `${date} ${h}`;
}
function relative(ts) {
  if (!ts) return "";
  const s = Math.round(ts - Date.now() / 1000), a = Math.abs(s);
  const t = a < 60 ? `${a} s` : a < 3600 ? `${Math.round(a / 60)} min` : a < 86400 ? `${Math.round(a / 3600)} h` : plur(Math.round(a / 86400), "day");
  return s >= 0 ? `in ${t}` : `${t} ago`;
}
// systemd only re-arms a timer when the service it started ends: for that minute its "next" time is already past.
// The next run of a Routines task is recomputed server side; other timers are read as they are, never shown as "ago".
const justStarting = ts => ts && ts <= S.state.now + 2;
const relativeNext = ts => justStarting(ts) ? "starting now" : relative(ts);
const nextCell = ts => !ts ? '<span class="muted">none planned</span>' : justStarting(ts) ? '<span class="muted">starting now</span>' : `${dateText(ts)}<small>${relative(ts)}</small>`;
const duration = s => s == null ? "not measured" : s < 60 ? `${s} s` : s < 3600 ? `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")} s` : `${Math.floor(s / 3600)} h ${Math.floor(s % 3600 / 60)} min`;
function cost(j, long) {
  if (j.cost == null) return "not counted";
  const v = `$${j.cost.toFixed(j.cost < 0.1 ? 3 : 2)}`;
  if (!(S.state?.subscription_engines || []).includes(j.engine)) return v;
  return long ? `≈ ${v} (API equivalent, included in the subscription)` : `<span title="API equivalent: included in the subscription">≈ ${v}</span>`;
}
const isTouch = () => matchMedia("(pointer:coarse)").matches;
// unavailable button: greyed but still tappable, to say why (a title does not show on touch)
const unavailable = reason => reason ? `aria-disabled="true" data-reason="${esc(reason)}" title="${esc(reason)}"` : "";
function toast(txt, isBad, undo) {
  const t = $("#toast");
  t.textContent = txt; t.className = "on" + (isBad ? " bad" : "");
  try { t.hidePopover(); t.showPopover(); } catch {}
  if (undo) {   // a wrong click can be undone (Approve and Reject sit side by side)
    const b = document.createElement("button");
    b.type = "button"; b.textContent = "Undo"; b.className = "undo";
    b.addEventListener("click", () => { t.className = ""; try { t.hidePopover(); } catch {} undo(); });
    t.append(" ", b);
  }
  clearTimeout(toast.t); toast.t = setTimeout(() => { t.className = ""; try { t.hidePopover(); } catch {} }, Math.max(isBad || undo ? 6000 : 2600, Math.min(10000, txt.length * 45)));
}
async function api(path, body) {
  const opts = body === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json", "X-Routines": "1"}, body: JSON.stringify(body)};
  let r;
  try { r = await fetch(path, opts); } catch (e) { throw new Error("The Routines server is not responding"); }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || `error ${r.status}`);
  return d;
}
function md(text) {
  if (!window.marked) return `<pre class="text">${esc(text)}</pre>`;
  const r = new marked.Renderer();
  r.html = t => esc(typeof t === "string" ? t : t.text);   // the HTML of a result (text from the web) is displayed, never executed
  // links: http(s) and anchors only (no javascript:); images: never loaded (tracking), a link instead
  const link = (href, title, text) => {
    if (href && typeof href === "object") ({href, title, text} = href);
    const u = String(href || "").trim();
    if (!/^(https?:\/\/|#)/i.test(u)) return esc(typeof text === "string" ? text.replace(/<[^>]*>/g, "") : u);
    const outside = u.startsWith("#") ? "" : ' target="_blank" rel="noopener noreferrer"';
    return `<a href="${esc(u)}"${outside}${title ? ` title="${esc(title)}"` : ""}>${text}</a>`;
  };
  r.link = link;
  r.image = (href, title, text) => {
    if (href && typeof href === "object") ({href, title, text} = href);
    const u = String(href || "").trim();
    return /^https?:\/\//i.test(u) ? `<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">[image: ${esc(text || u)}]</a>` : esc(text || "");
  };
  return marked.parse(text || "", {renderer: r, breaks: true});
}
function externalLink(u) { return /^https?:\/\//.test(u || "") ? u : ""; }

// ---- custom menu (no native select) ---------------------------------------------------------------------------------
function menu(button, items, pick, {filter = false, value = null} = {}) {
  if (menu.open && menu.button === button) { closeMenu(); return; }   // second press on the same button: close
  closeMenu();
  const m = document.createElement("div");
  m.className = "menu"; m.setAttribute("role", "menu"); m.tabIndex = -1;
  const render = q => {
    let html = "", grp = null;
    for (const it of items.filter(i => !q || (i.label + " " + (i.group || "")).toLowerCase().includes(q.toLowerCase()))) {
      if (it.group !== grp) { grp = it.group; if (grp) html += `<div class="grp" role="presentation">${esc(grp)}</div>`; }
      html += `<button type="button" role="menuitemradio" aria-checked="${it.value === value}" data-v="${esc(it.value)}" class="${it.value === value ? "sel" : ""}">${esc(it.label)}${it.rare ? '<span class="rare">rare</span>' : ""}${it.hint ? `<span class="h">${esc(it.hint)}</span>` : ""}</button>`;
    }
    $(".items", m).innerHTML = html || '<div class="mempty">No results</div>';
  };
  m.innerHTML = (filter ? '<input type="search" placeholder="Filter" aria-label="Filter the list" enterkeyhint="search" autocomplete="off">' : "") + '<div class="items"></div>';
  // inside a modal dialog (top layer), a menu appended to body would stay hidden behind it
  (button.closest("dialog[open]") || document.body).appendChild(m);
  render("");
  const place = () => {   // under the button, or above if there is more room; redone when the screen changes (keyboard, scroll)
    const r = button.getBoundingClientRect(), h = window.visualViewport?.height || innerHeight;
    m.style.minWidth = Math.min(Math.max(200, r.width), innerWidth - 16) + "px";
    const below = h - r.bottom - 12, above = r.top - 12;
    m.style.maxHeight = "";
    const natural = Math.min(m.scrollHeight, 360);
    const goDown = below >= natural || below >= above;
    m.style.maxHeight = Math.max(120, Math.min(360, goDown ? below : above)) + "px";
    m.style.top = (goDown ? r.bottom + 6 : Math.max(8, r.top - 6 - m.offsetHeight)) + "px";
    m.style.left = Math.max(8, Math.min(r.left, innerWidth - m.offsetWidth - 8)) + "px";
  };
  place();
  menu.place = place;
  menu.button = button; button.setAttribute("aria-expanded", "true");   // menu open: tells screen readers (and agents) that the list is there
  const field = $("input", m);
  if (field) field.addEventListener("input", () => { render(field.value); place(); });
  // keyboard: focus in the list; touch: only the current choice is highlighted
  const sel = $("button.sel", m);
  if (sel) m.scrollTop = Math.max(0, sel.offsetTop - m.clientHeight / 2);
  if (field && !isTouch()) field.focus(); else if (sel) sel.focus({preventScroll: true}); else if (!isTouch()) $("button[data-v]", m)?.focus({preventScroll: true}); else m.focus({preventScroll: true});
  m.addEventListener("click", e => { const b = e.target.closest("button[data-v]"); if (b) { closeMenu(); button.focus(); pick(b.dataset.v); } });
  m.addEventListener("keydown", e => {
    const bs = $$("button[data-v]", m), i = bs.indexOf(document.activeElement);
    if (e.key === "ArrowDown") { e.preventDefault(); if (field && document.activeElement === field) (bs[0] || field).focus(); else bs[Math.min(bs.length - 1, i + 1)]?.focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); if (i <= 0 && field && document.activeElement !== field) field.focus(); else if (i <= 0 && !field) bs[bs.length - 1]?.focus(); else bs[Math.max(0, i - 1)]?.focus(); }
    else if (e.key === "Home") { e.preventDefault(); (bs[0] || field)?.focus(); }
    else if (e.key === "End") { e.preventDefault(); bs[bs.length - 1]?.focus(); }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeMenu(); button.focus(); }
    else if (e.key === "Tab") { closeMenu(); }
    else if (e.key === "Enter" && document.activeElement === field) { e.preventDefault(); bs[0]?.click(); }
  });
  setTimeout(() => document.addEventListener("pointerdown", menu.outside = e => { if (!m.contains(e.target) && !button.contains(e.target)) closeMenu(); }), 0);
  menu.open = m;
}
function closeMenu() {
  menu.open?.remove(); menu.open = null; menu.place = null;
  menu.button?.setAttribute("aria-expanded", "false"); menu.button = null;
  if (menu.outside) document.removeEventListener("pointerdown", menu.outside);
}

// ---- data ----------------------------------------------------------------------------------------------------------
async function load(fresh) {
  try {
    S.state = await api("/api/state" + (fresh ? "?fresh=1" : ""));
    S.error = null;
  } catch (e) { S.error = e.message; }
  renderNav();
  $("#updated").textContent = S.error ? "Offline" : `Updated ${dateText(S.state.now).replace("today ", "")}`;
  $("#updated").classList.toggle("off", !!S.error);
}
async function engines() {
  if (!S.engines || Date.now() - S.engines.t > 60000) S.engines = {...await api("/api/engines"), t: Date.now()};
  return S.engines;
}
function engineItems(mo, withNoAI) {
  const family = {auto: "Automatic", agy: "Antigravity (Google)", claude: "Claude", local: "Local model (llama-swap)", openrouter: "OpenRouter"};
  const it = mo.engines.map(m => ({value: m.key, label: m.label.replace(/ \((subscription|OpenRouter|local)\)$/, ""), group: family[m.family],
    rare: m.family === "openrouter", hint: m.family === "local" ? (m.loaded ? "loaded" : "not loaded") : ""}));
  if (withNoAI) it.unshift({value: "browsie", label: "Browsie: browser logged in to an account", group: "No model chosen here"});
  return it;
}
const engineLabel = (mo, key) => key === "browsie" ? "Browsie (logged-in browser)" : key === "script" ? "Script (no AI)" : (mo?.engines.find(m => m.key === key)?.label || key);

// ---- navigation ------------------------------------------------------------------------------------------------------
function renderNav() {
  const c = S.state?.counters || {};
  const link = (h, l, n, cls) => `<a href="#${h}" data-v="${h}">${ic(h)}<span>${l}</span>${n ? `<span class="n ${cls || ""}">${n}</span>` : ""}</a>`;
  $("#nav").innerHTML = link("today", "Today", c.running ? `${c.running}<span class="txt"> running</span>` : "", "live") +
    link("schedule", "Schedule", "") +
    link("to-review", "To review", c.to_review || "", "orange") +
    link("history", "History", S.state ? openFailures().length || "" : "", "red") +
    link("repairs", "Repairs", "") +
    '<div class="sep"></div>' + link("settings", "Settings", "");
  const v = (location.hash.slice(1) || "today").split("/")[0];
  const active = {task: "schedule", run: "history"}[v] || v;
  $$("#nav a").forEach(a => { a.classList.toggle("on", a.dataset.v === active); a.toggleAttribute("aria-current", a.dataset.v === active); });
  document.title = (c.to_review ? `(${c.to_review}) ` : "") + "Routines";
}
function isEditing() {
  const a = document.activeElement;
  return (a && /^(TEXTAREA|INPUT)$/.test(a.tagName) && $("#view").contains(a)) || $("#dlg").open || menu.open || $("#view [data-confirm]") || $$("#view video").some(v => !v.paused);
}
async function router(refresh) {
  if (refresh && isEditing()) return;
  const turn = router.turn = (router.turn || 0) + 1;   // a slow answer for a view already left does not replace the current view
  const [v, a, b] = (location.hash.slice(1) || "today").split("/").map(decodeURIComponent);
  renderNav();
  const view = $("#view");
  if (!S.state && S.error) { view.innerHTML = errorPage(S.error); return; }
  if (!S.state) return;
  const y = scrollY;
  try {
    const views = {today: todayView, schedule: scheduleView, "to-review": toReview, history: historyView, repairs: repairsView, task: () => taskView(a), run: () => runView(a, b), settings: settings};
    const html = await (Object.hasOwn(views, v) ? views[v] : todayView)();
    if ((refresh && isEditing()) || turn !== router.turn) return;
    const folds = refresh ? new Map($$("details", view).map(d => [foldKey(d), d.open])) : new Map();
    const focus = refresh && view.contains(document.activeElement) ? focusKey(document.activeElement) : "";
    // already loaded media stay in place (no reload nor lost scroll every 10 s)
    const media = refresh ? new Map($$("[data-media]", view).map(m => [m.dataset.media, [m, $(".strip", m)?.scrollLeft || 0]])) : new Map();
    view.innerHTML = `<div class="page">${html}</div>`;
    for (const m of $$("[data-media]", view)) { const o = media.get(m.dataset.media); if (o) { m.replaceWith(o[0]); const b = $(".strip", o[0]); if (b) b.scrollLeft = o[1]; } }
    for (const d of $$("details", view)) { const o = folds.get(foldKey(d)); if (o !== undefined) d.open = o; }
    if (focus) { try { $(focus, view)?.focus({preventScroll: true}); } catch {} }
    wire(view);
    if (refresh) scrollTo(0, y);
  } catch (e) { if (turn === router.turn) view.innerHTML = errorPage(e.message); }
}
// refresh every 10 s: find the same open section and the same button (keyboard) in the new page
const foldKey = d => (d.closest("[data-key]")?.dataset.key || "") + "|" + ($("summary", d)?.textContent || "").replace(/\s*\(\d+\)/, "");
function focusKey(el) {
  const attrs = ["data-act", "data-id", "data-p", "data-b", "data-f", "data-v", "data-unit", "data-href", "href", "id"].filter(a => el.hasAttribute(a));
  if (!attrs.length) return "";
  const card = el.closest("[data-key]");
  return (card ? `[data-key="${CSS.escape(card.dataset.key)}"] ` : "") + el.tagName.toLowerCase() + attrs.map(a => `[${a}="${CSS.escape(el.getAttribute(a))}"]`).join("");
}
const errorPage = m => `<div class="page"><div class="empty"><b>Can't load Routines</b><span>${esc(m)}</span><button class="btn pri" data-act="reload">${ic("refresh", 14)}Retry</button></div></div>`;
const title = (t, sub, actions = "", crumbs = "", tip = "") => `${crumbs ? `<div class="crumbs">${crumbs}</div>` : ""}<div class="title"><div><h1${tip ? ` title="${esc(tip)}"` : ""}>${esc(t)}</h1>${sub ? `<div class="sub">${sub}</div>` : ""}</div><div class="actions">${actions}</div></div>`;

// failures of the last 7 days waiting for an action (or with the given `regle`), one entry per task, newest first
function openFailures(settled) {
  const by = new Map();
  for (const j of S.state.runs) {
    if (!FAILURES.includes(j.status) || j.started <= S.state.now - 7 * 86400 || (settled ? j.settled !== settled : j.settled)) continue;
    if (!by.has(j.task)) by.set(j.task, []);
    by.get(j.task).push(j);
  }
  return [...by.values()];
}
const FREQUENT = /^(every \d+ min|every minute)/;
// the logo of the project a row belongs to; without one, the project's initial (or a clock for no project)
function logo(project) {
  if (project && S.state.icons.includes(project)) return `<img class="logo" src="/api/icon?project=${encodeURIComponent(project)}" alt="" title="${esc(project)}" width="20" height="20" loading="lazy">`;
  return `<span class="logo" title="${esc(project || "No project")}" aria-hidden="true">${project ? esc(project.split("/").pop()[0].toUpperCase()) : ic("schedule", 13)}</span>`;
}
const taskLogo = id => logo(S.state.tasks.find(t => t.id === id)?.logo_project);
const nextRow = p => `<a class="row l-next" href="${esc(p.link)}"><div class="name has-logo">${logo(p.project)}${esc(p.name)}</div><div class="cell">${nextCell(p.when)}</div><div><span class="chip ${p.src === "Routines" ? "src" : ""}">${esc(p.src)}</span></div></a>`;

// ---- Today -------------------------------------------------------------------------------------------------------
function allUpcoming(hours) {
  const lim = S.state.now + hours * 3600, out = [];
  for (const t of S.state.tasks) if (t.next && t.next < lim) out.push({name: t.name, when: t.next, project: t.logo_project, src: "Routines", link: `#task/${t.id}`, frequent: FREQUENT.test(t.when_text || "")});
  for (const m of S.state.others.timers) {
    if (!m.next || m.next > lim || m.system || FREQUENT.test(m.when)) continue;   // reruns every few minutes would drown the list
    out.push({name: m.name, when: m.next, project: m.project, src: "PC timer", link: "#schedule"});
  }
  return out.sort((a, b) => a.when - b.when);
}
function resumeTime(ts) {
  const d = new Date(ts * 1000), isToday = new Date().toDateString() === d.toDateString();
  return d.toLocaleString("en-GB", isToday ? {hour: "2-digit", minute: "2-digit"} : {month: "short", day: "numeric", hour: "2-digit", minute: "2-digit"});
}
function todayView() {
  const e = S.state, c = e.counters, now = e.now;
  const runningRuns = e.runs.filter(j => j.status === "en_cours");
  const failedCount = e.runs.filter(j => FAILURES.includes(j.status) && j.started > now - 7 * 86400).length;
  const openOnes = openFailures();   // neither hidden, nor followed by a success, nor paused since
  const upcoming = allUpcoming(24), next = allUpcoming(24 * 366).find(p => p.src === "Routines");
  let h = title("Today", "", `<button class="btn" data-act="refresh">${ic("refresh", 14)}Refresh</button>`, "", "Scheduled AI tasks: what is running, what waits for your approval, what is coming.");
  if (!e.tasks.length) return h + `<div class="empty"><b>No tasks yet</b><span>Schedule a task that runs by itself, then review what it produces here.</span><button class="btn pri" data-act="new-task">${ic("plus", 14)}New task</button></div>`;
  // inline summary strip: no orphan KPI boxes
  const quietLine = [];
  if (runningRuns.length) quietLine.push(`<a class="sum-item live" href="#history"><span class="dot ok" aria-hidden="true"></span><span class="num">${runningRuns.length}</span> running</a>`);
  if (c.to_review) quietLine.push(`<a class="sum-item warn" href="#to-review"><span class="num">${c.to_review}</span> ${c.to_review === 1 ? "draft to review" : "drafts to review"}</a>`);
  if (openOnes.length) quietLine.push(`<a class="sum-item bad" href="#history" data-failures="1" title="${esc(`${plur(failedCount, "failed run")} in 7 days, settled ones included`)}"><span class="num">${openOnes.length}</span> ${openOnes.length === 1 ? "failing task" : "failing tasks"}</a>`);
  if (!openOnes.length && failedCount) quietLine.push(`<a href="#history" data-failures="1">${plur(failedCount, "failed run")} in 7 days, none waiting</a>`);
  quietLine.push(next ? `<a href="${esc(next.link)}">Next routine ${relativeNext(next.when)}: ${esc(next.name)}</a>` : `<a href="#schedule">No routine scheduled</a>`);
  h += `<div class="quiet">${quietLine.join("")}</div>`;
  if (runningRuns.length) h += `<section><div class="head"><h2>Running</h2></div><div class="rows">${runningRuns.map(runRow).join("")}</div></section>`;
  const todo = [];
  if (c.to_review) todo.push(`<div class="alert attention">${alertIcon("alert")}<div><b>${plur(c.to_review, "draft")} to review</b><div class="det">Nothing is published without your approval.</div></div><div class="cs"><a class="btn pri" href="#to-review">Review</a></div></div>`);
  for (const js of openOnes) {
    const j = js[0], what = js.length > 1 ? `failed ${js.length} times` : (STATUSES[j.status] || [, j.status])[1].toLowerCase();
    todo.push(`<div class="alert severe">${alertIcon("xcircle")}<div><b>${esc(j.name)}: ${esc(what)}</b><div class="det summary">${js.length > 1 ? "Last failure " : ""}${dateText(j.started)}. ${esc(j.explanation || j.summary || "See the log")}</div></div><div class="cs"><a class="btn" href="#run/${esc(j.task)}/${esc(j.run)}">View</a><button class="btn" data-act="run" data-id="${esc(j.task)}">Run again</button><button class="btn ghost" data-act="hide" data-id="${esc(j.task)}" data-p="${esc(js.map(x => x.run).join(","))}" aria-label="Hide alert for ${esc(j.name)}" title="Remove from this list (the runs stay in History)">Hide</button></div></div>`);
  }
  for (const t of e.tasks.filter(t => t.problems.length)) todo.push(`<div class="alert severe">${alertIcon("xcircle")}<div><b>Task file “${esc(t.name)}” rejected</b><div class="det">${esc(t.problems.join("; "))}</div></div><div class="cs"><a class="btn" href="#task/${esc(t.id)}">View</a></div></div>`);
  for (const t of e.tasks.filter(t => t.paused && t.paused_by === "script")) todo.push(`<div class="alert attention">${alertIcon("alert")}<div><b>${esc(t.name)}: paused itself</b><div class="det summary">${esc(t.pause_reason || "Waiting for your decision")}</div></div><div class="cs"><a class="btn" href="#task/${esc(t.id)}">View</a><button class="btn" data-act="resume" data-id="${esc(t.id)}">Resume</button></div></div>`);
  if (!e.telegram) todo.push(`<div class="alert info">${alertIcon("info")}<div><b>Telegram notifications not connected</b><div class="det">TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are missing from ~/.config/routines/telegram.env. Failures are not sent.</div></div></div>`);
  h += `<section><div class="head"><h2>Needs you</h2></div>${todo.length ? `<div class="alerts">${todo.join("")}</div>` : `<div class="empty-inline">${ic("check", 14)}Nothing needs you</div>`}</section>`;
  // usage limit: not a failure, the task restarts by itself after the reset
  for (const t of e.tasks) {
    const j = t.last;
    if (j?.status !== "limite") continue;
    h += `<a class="discreet" href="#run/${esc(t.id)}/${esc(j.run)}">${ic("clock", 14)}<span>${esc(t.name)}: waiting for the Claude usage limit. ${j.resume_scheduled === false ? "Not rescheduled (task paused or inactive): use Run" : j.resume_at ? `Starts again by itself around ${esc(resumeTime(j.resume_at))}` : "Starts again by itself after the reset"}${j.limit_label ? ` (${esc(j.limit_label)})` : ""}</span></a>`;
  }
  for (const js of openFailures("pause")) h += `<a class="discreet" href="#run/${esc(js[0].task)}/${esc(js[0].run)}">${ic("clock", 14)}<span>${esc(js[0].name)}: paused after ${plur(js.length, "failed run")}, last ${dateText(js[0].started)}</span></a>`;
  // the next few rows; the rest, including what repeats every few minutes, folded
  const heading = upcoming.filter(p => !p.frequent).slice(0, 4), rest = upcoming.filter(p => !heading.includes(p));
  h += `<section><div class="head"><h2>Next 24 hours</h2><a href="#schedule">Full schedule</a></div>${upcoming.length ? `${heading.length ? `<div class="rows">${heading.map(nextRow).join("")}</div>` : ""}${rest.length ? `<details class="fold more"><summary>More (${rest.length})</summary><div class="rows">${rest.map(nextRow).join("")}</div></details>` : ""}` : '<div class="empty row-quiet">No runs planned in the next 24 hours.</div>'}</section>`;
  // last run of each task: a block without failures fits in one line
  const seen = new Set(), latest = e.runs.filter(j => j.status !== "en_cours" && !seen.has(j.task) && seen.add(j.task)).slice(0, 8);
  const failed = latest.filter(j => FAILURES.includes(j.status) && !j.settled).length;
  h += `<section>${latest.length ? `<details class="fold more"><summary>Latest runs: ${failed ? `${failed} of ${latest.length} tasks failed` : `no open failure (${plur(latest.length, "task")})`}</summary><div class="rows">${latest.map(runRow).join("")}</div><p><a href="#history">Full history</a></p></details>` : '<div class="empty row-quiet">No runs yet.</div>'}</section>`;
  return h;
}
function runRow(j) {
  const isRunning = j.status === "en_cours";
  return `<a class="row l-run" title="Started ${esc(STARTED_BY[j.by] || j.by || "")}, cost ${j.cost == null ? "not counted" : "$" + j.cost.toFixed(3)}" href="#run/${esc(j.task)}/${esc(j.run)}"><div class="name has-logo">${taskLogo(j.task)}${esc(j.name)}<small title="${esc(fixed(j) ? fixedText(j) + " " + (j.explanation || j.summary || "") : j.explanation || j.summary || (isRunning ? "running" : ""))}">${fixed(j) ? esc(fixedText(j)) + " " : ""}${esc(j.explanation || j.summary || (isRunning ? "running" : ""))}</small></div>
    <div class="cell">${dateText(j.started)}<small>${isRunning ? `for ${duration(Math.round(S.state.now - j.started))}` : relative(j.started)}</small></div>
    <div class="cell hide-m">${isRunning ? "" : duration(j.duration)}<small>${j.drafts ? plur(j.drafts, "draft") : ""}</small></div>
    <div class="cell hide-m">${j.cost == null ? "" : cost(j)}<small>${j.by === "minuteur" ? "" : `started ${STARTED_BY[j.by] || esc(j.by || "")}`}</small></div>
    <div>${runStatus(j)}</div></a>`;
}

// ---- Schedule ----------------------------------------------------------------------------------------------------------
function scheduleView() {
  const e = S.state, f = S.f, q = f.q.trim().toLowerCase();
  const keepTask = (name, extra = "") => !q || (name + " " + extra).toLowerCase().includes(q);
  const show = s => f.src === "all" || f.src === s;
  const agentFamily = m => !m || m === "-" ? "none" : /local/i.test(m) ? "local" : /openrouter/i.test(m) ? "openrouter" : /agy|gemini/i.test(m) ? "agy" : "other";
  const keepAI = family => f.ai === "all" || (family || "none") === f.ai;
  const tasks = e.tasks.filter(t => keepTask(t.name, t.description + " " + t.project + " " + (t.engine_text || "")) &&
    (f.state === "all" || (f.state === "active" ? t.active && !t.paused && !t.asleep : (t.paused || !t.active || t.asleep))) &&
    keepAI(t.engine_family));
  const mins = e.others.timers.filter(m => keepTask(m.name, m.command) && (f.state !== "pause" || !m.active) && keepAI("none"));
  const agents = e.others.agents.filter(j => keepTask(j.name) && (f.state !== "pause" || j.paused) && keepAI(agentFamily(j.engine)));
  const others = [...(e.others.hermes || []).map(c => ({...c, src: "Hermes"})), ...e.others.crontab.map(c => ({...c, src: "crontab", engine_family: "none"}))]
    .filter(c => keepTask(c.name, (c.command || "") + " " + (c.engine_text || "")) &&
      (f.state === "all" || (c.src === "Hermes" ? (f.state === "active" ? !c.paused : !!c.paused) : f.state === "active")) &&
      keepAI(c.engine_family));
  const seg = (key, opts, name) => `<div class="seg" role="group" aria-label="${name}">${opts.map(([v, l]) => `<button type="button" class="${f[key] === v ? "on" : ""}" data-f="${key}" data-v="${v}" aria-pressed="${f[key] === v}">${l}</button>`).join("")}</div>`;
  const total = (show("routines") ? tasks.length : 0) + (show("pc") ? mins.length : 0) + (show("agents") ? agents.length : 0) + (show("others") ? others.length : 0);
  let h = title("Schedule", "", `<button class="btn pri" data-act="new-task">${ic("plus", 14)}New task</button>`, "", "Everything scheduled on this machine. Routines tasks can be paused here; the rest is read only.");
  h += `<div class="filters"><span class="lab">Source</span>${seg("src", [["all", "All"], ["routines", "Routines"], ["pc", 'PC timers'], ["agents", "Browsie"], ["others", "Other"]], "Source")}
    <span class="lab">Status</span>${seg("state", [["all", "All"], ["active", "Active"], ["pause", "Paused"]], "Status")}
    <span class="lab">Model</span>${seg("ai", [["all", "All"], ["local", "Local"], ["agy", "Antigravity"], ["openrouter", "OpenRouter"], ["none", "No AI"]], "Model")}
    <input type="search" id="q" placeholder="Search tasks" value="${esc(f.q)}" aria-label="Search tasks" enterkeyhint="search" autocomplete="off"><span class="n" role="status">${plur(total, "result")}</span></div>`;
  const chips = [];
  if (f.src !== "all") chips.push(`<button data-clear="src">Source: ${{routines: "Routines", pc: "PC timers", agents: "Browsie", others: "Other"}[f.src]} ${ic("x", 12)}</button>`);
  if (f.state !== "all") chips.push(`<button data-clear="state">${f.state === "active" ? "Active" : "Paused"} ${ic("x", 12)}</button>`);
  if (f.ai !== "all") chips.push(`<button data-clear="ai">Model: ${{local: "Local", agy: "Antigravity", openrouter: "OpenRouter", none: "No AI"}[f.ai]} ${ic("x", 12)}</button>`);
  if (f.q) chips.push(`<button data-clear="q">“${esc(f.q)}” ${ic("x", 12)}</button>`);
  if (chips.length) h += `<div class="active-filters">${chips.join("")}<button data-clear="all">Clear all</button></div>`;
  if (show("routines")) {
    h += `<section><div class="head"><h2>Routines tasks<span class="count-n">${tasks.length}</span></h2></div>`;
    const headerRow = '<div class="row header-row l-grid"><div>Task</div><div>When</div><div>Next run</div><div>Last run</div><div class="acts"></div></div>';
    // with no filter or search: paused, inactive or sleeping tasks fold under the running ones
    const range = f.state === "all" && !q ? tasks.filter(t => (t.paused || !t.active || t.asleep) && t.paused_by !== "script" && !t.problems.length && !t.running) : [];
    const shown = tasks.filter(t => !range.includes(t));
    h += tasks.length ? `${shown.length ? `<div class="rows">${headerRow}${shown.map(taskRow).join("")}</div>` : ""}${range.length ? `<details class="fold more"><summary>Paused, asleep or inactive (${range.length})</summary><div class="rows">${range.map(taskRow).join("")}</div></details>` : ""}`
      : `<div class="empty">${e.tasks.length ? "No tasks match the filters." : "No tasks yet."}<button class="btn pri" data-act="new-task">${ic("plus", 14)}Create a task</button></div>`;
    h += "</section>";
  }
  if (show("pc") && (e.others.timers.length || f.src === "pc")) {
    const user = mins.filter(m => !m.system), sys = mins.filter(m => m.system);
    const allQuiet = f.src === "all" && !q && f.state === "all" && user.every(m => m.active && (m.running || !m.last || m.result === "ok"));
    h += `<section><div class="head"><h2>PC timers<span class="count-n">${user.length}</span></h2><span class="muted">systemd, read only</span></div>`;
    h += !user.length ? '<div class="empty row-quiet">No timers.</div>' : allQuiet ? `<details class="fold more"><summary>All timers on, no failure (${user.length})</summary><div class="rows">${user.map(timerRow).join("")}</div></details>` : `<div class="rows">${user.map(timerRow).join("")}</div>`;
    if (sys.length) h += `<details class="fold" style="margin-top:10px"><summary>System timers (${sys.length})</summary><div class="rows">${sys.map(timerRow).join("")}</div></details>`;
    h += "</section>";
  }
  if (show("agents") && (e.others.agents.length || f.src === "agents")) {
    h += `<section><div class="head"><h2>Scheduled in Browsie<span class="count-n">${agents.length}</span></h2></div>`;
    h += agents.length ? `<div class="rows">${agents.map(j => `<div class="row l-grid"><div class="name">${esc(j.name)}<small>${esc(j.profile ? `profile ${j.profile}` : "")}</small></div><div class="cell">${esc(j.when || "")}</div><div class="cell">${esc(j.state || "")}</div><div class="cell hide-m">${esc(j.engine && j.engine !== "-" ? j.engine : "")}</div><div>${j.paused ? pill("idle", "Paused") : j.error ? pill("bad", "Unreachable") : pill("ok", "Active")}</div></div>`).join("")}</div>`
      : '<div class="empty row-quiet" title="Tasks scheduled in Browsie show up here.">Nothing scheduled.</div>';
    h += "</section>";
  }
  if (show("others") && ((e.others.hermes || []).length || e.others.crontab.length || f.src === "others")) {
    h += `<section><div class="head"><h2>Other schedules<span class="count-n">${others.length}</span></h2><span class="muted">${(e.others.hermes || []).length ? "Hermes (pause and resume) and crontab (read only)" : "crontab, read only"}</span></div>`;
    h += others.length ? `<div class="rows"><div class="row header-row l-grid"><div>Task</div><div>When</div><div>Next run</div><div>Last run</div><div class="acts"></div></div>${others.map(c => {
      if (c.src === "Hermes") {
        const state = c.error ? pill("bad", "Unreachable") : c.paused ? pill("idle", "Paused") : pill("ok", "Active");
        const sub = [c.command, c.engine_text].filter(Boolean).join(" / ");
        const btn = !c.error && c.id ? `<button class="btn ghost" data-act="${c.paused ? "hermes-resume" : "hermes-pause"}" data-id="${esc(c.id)}" aria-label="${c.paused ? "Resume" : "Pause"} ${esc(c.name)}">${c.paused ? "Resume" : "Pause"}</button>` : "";
        return `<div class="row l-grid"><div class="name">${esc(c.name)} ${state}<small title="${esc(sub)}">${esc(sub)}</small></div><div class="cell">${esc(c.when || "")}</div><div class="cell">${c.next ? nextCell(c.next) : `<span class="muted">${c.paused ? "paused" : "none planned"}</span>`}</div><div class="cell hide-m">${c.last ? `${status(c.last.status)}<small>${relative(c.last.started)}</small>` : '<span class="muted">never run</span>'}</div><div class="acts"><span class="chip">Hermes</span>${btn}</div></div>`;
      }
      return `<div class="row l-grid"><div class="name">${esc(c.name)}<small title="${esc(c.command || "")}">${esc(c.command || "")}</small></div><div class="cell">${esc(c.when || "")}</div><div class="cell"></div><div class="cell hide-m"></div><div class="acts"><span class="chip">${esc(c.src)}</span></div></div>`;
    }).join("")}</div>` : '<div class="empty">Nothing in crontab.</div>';
    h += "</section>";
  }
  return h;
}
function taskRow(t) {
  const d = t.last;
  const state = t.problems.length ? pill("bad", "Task file rejected") : t.running ? pill("run", "Running") : t.paused ? pill("idle", "Paused") : !t.active ? pill("idle", t.waiting ? "Waiting" : "Inactive") : t.asleep ? pill("idle", "Asleep") : "";
  const meta = [t.project, t.engine_text].filter(Boolean).map(x => `<span>${esc(x)}</span>`).join("");
  return `<div class="row clickable l-grid" data-href="#task/${esc(t.id)}" role="link" tabindex="0"><div class="name has-logo">${logo(t.logo_project)}${esc(t.name)} ${state}<small class="meta" title="${esc([t.project, t.engine_text].filter(Boolean).join(", "))}">${meta}</small></div>
    <div class="cell">${esc(t.when_text || t.when || "not scheduled")}</div>
    <div class="cell">${t.next ? nextCell(t.next) : `<span class="muted"${t.asleep ? ` title="${esc(t.asleep)}"` : ""}>${t.paused ? "paused" : !t.active ? "inactive" : t.asleep ? "when needed" : "none planned"}</span>`}</div>
    <div class="cell">${d ? `${status(d.status)}<small>${relative(d.started)}</small>` : '<span class="muted">never run</span>'}</div>
    <div class="acts"><button class="btn" data-act="run" data-id="${esc(t.id)}" aria-label="Run ${esc(t.name)}" ${unavailable(blockedReason(t))}>Run</button>
      ${t.active ? `<button class="btn ghost" data-act="${t.paused ? "resume" : "pause"}" data-id="${esc(t.id)}" aria-label="${t.paused ? "Resume" : "Pause"} ${esc(t.name)}">${t.paused ? "Resume" : "Pause"}</button>` : ""}</div></div>`;
}
const blockedReason = t => t.running ? "Already running" : t.problems?.length ? "Task file rejected: see the details" : t.waiting ? `Waiting: ${t.waiting}` : "";
function timerRow(m) {
  const res = m.running ? pill("run", "Running") : !m.last ? pill("idle", "Never run") : m.result === "ok" ? pill("ok", "Succeeded") : pill("bad", `Failed (${m.result}${m.code && m.code !== "0" ? ", code " + m.code : ""})`);
  return `<div class="row l-grid"><div class="name has-logo">${logo(m.project)}${esc(m.name)}<small title="${esc(m.command)}">${esc(m.unit)}${m.active ? "" : " / disabled"}</small></div>
    <div class="cell">${esc(m.when || "not scheduled")}</div><div class="cell">${nextCell(m.next)}</div>
    <div class="cell">${res}<small>${m.last ? relative(m.last) : ""}</small></div>
    <div class="acts"><button class="btn ghost" data-act="log" data-unit="${esc(m.unit)}" data-name="${esc(m.name)}" data-command="${esc(m.command || "")}" aria-label="Log of ${esc(m.name)}">Log</button></div></div>`;
}

// ---- To review ---------------------------------------------------------------------------------------------------------
// Filters: one brick = one key of S.f, the value read on the draft and its label. Adding one = one line here.
const PLATFORMS = {tiktok: "TikTok", facebook: "Facebook", instagram: "Instagram", youtube: "YouTube", linkedin: "LinkedIn", x: "X", telegram: "Telegram"};
const platformName = p => { const k = String(p || "").split(" ")[0].toLowerCase(); return PLATFORMS[k] || (k ? k.charAt(0).toUpperCase() + k.slice(1) : "No platform"); };
const projectName = p => p ? p.split(/[-_]/).map(m => m.charAt(0).toUpperCase() + m.slice(1)).join(" ") : "No project";
const kindName = n => { n = (S.state.kinds || {})[n] || n; return n ? n.charAt(0).toUpperCase() + n.slice(1) : "Other"; };
const DRAFT_FILTERS = [
  {k: "dProject", name: "Project", everyLabel: "All projects", val: b => b.project || "", label: projectName, asChips: true},
  {k: "dAccount", name: "Account", everyLabel: "All accounts", val: b => b.account || "", label: v => v || "No account"},
  {k: "dPlatform", name: "Platform", everyLabel: "All platforms", val: b => platformName(b.platform), label: v => v},
  {k: "dKind", name: "Type", everyLabel: "All types", val: b => kindName(b.kind), label: v => v},
  {k: "dTask", name: "Task", everyLabel: "All tasks", val: b => b.task_name || b.task, label: v => v},
];
const DRAFT_SORTS = {newest: "Newest first", oldest: "Oldest first"};
// chosen value: "" = all, otherwise "=" + value (an empty value, "No project", stays selectable)
const inBrick = (br, b) => !S.f[br.k] || "=" + br.val(b) === S.f[br.k];
const hasStatus = (b, s = S.f.dStatus) => s === "all" || b.status === s;
const searchableText = b => [draftTitle(b.title), b.text, b.context, b.account, b.task_name].join(" ").toLowerCase();
const matchesSearch = b => { const q = S.f.dSearch.trim().toLowerCase(); return !q || searchableText(b).includes(q); };
// the drafts that pass every filter but `sauf`: the count each choice shows
const filteredDrafts = (except = null, status = S.f.dStatus) => S.state.drafts.filter(b => !b.elsewhere && hasStatus(b, status) && matchesSearch(b) && DRAFT_FILTERS.every(br => br.k === except || inBrick(br, b)));
function filterChoices(br) {
  const by = new Map();
  for (const b of filteredDrafts(br.k)) by.set(br.val(b), (by.get(br.val(b)) || 0) + 1);
  if (S.f[br.k] && !by.has(S.f[br.k].slice(1))) by.set(S.f[br.k].slice(1), 0);   // the current choice stays visible, even at zero
  return [...by].sort((a, b) => b[1] - a[1] || br.label(a[0]).localeCompare(br.label(b[0])));
}
const brickItems = br => [{value: "", label: br.everyLabel, hint: String(filteredDrafts(br.k).length)}, ...filterChoices(br).map(([v, n]) => ({value: "=" + v, label: br.label(v), hint: String(n)}))];
function toReview() {
  const f = S.f, list = filteredDrafts();
  if (f.dSort === "oldest") list.reverse();
  const n = s => filteredDrafts(null, s).length;
  let h = title("To review", "", "", "", "The texts prepared by the tasks (replies, messages, posts). Nothing is published without your approval.");
  h += `<details class="note"><summary>How approval works</summary>Approve marks the text as ready. A task that has its own sending script picks it up from there; otherwise Copy puts the text on the clipboard.</details>`;
  const away = S.state.review_elsewhere;
  if (away?.count) h += `<p class="muted">${plur(away.count, "draft")} ${away.count === 1 ? "is" : "are"} decided in ${away.url ? `<a href="${esc(away.url)}" target="_blank" rel="noopener">${esc(away.name)}</a>` : esc(away.name)}.</p>`;
  h += `<div class="filters filters-b"><div class="seg" role="group" aria-label="Status">${[["a_valider", "To review"], ["valide", "Approved"], ["publie", "Published"], ["rejete", "Rejected"], ["all", "All"]].map(([v, l]) => `<button type="button" class="${f.dStatus === v ? "on" : ""}" data-f="dStatus" data-v="${v}" aria-pressed="${f.dStatus === v}">${l} (${n(v)})</button>`).join("")}</div>
    <input type="search" id="dSearch" placeholder="Search drafts" aria-label="Search drafts" value="${esc(f.dSearch)}" enterkeyhint="search" autocomplete="off">`;
  for (const br of DRAFT_FILTERS.filter(x => x.asChips)) {
    const total = filteredDrafts(br.k).length;
    if (!total && !f[br.k]) continue;
    h += `<div class="chips-f" role="group" aria-label="${br.name}"><span class="lab">${br.name}</span>${[["", br.everyLabel, total], ...filterChoices(br).map(([v, c]) => ["=" + v, br.label(v), c])].map(([v, l, c]) => `<button type="button" class="pf${f[br.k] === v ? " on" : ""}" data-f="${br.k}" data-v="${esc(v)}" aria-pressed="${f[br.k] === v}">${esc(l)}<span>${c}</span></button>`).join("")}</div>`;
  }
  h += `<div class="menus-f">${DRAFT_FILTERS.filter(x => !x.asChips).filter(br => f[br.k] || filterChoices(br).length > 1).map(br => `<button class="pick${f[br.k] ? " chosen" : ""}" aria-haspopup="menu" aria-expanded="false" type="button" data-brick="${br.k}" aria-label="${br.name}: ${esc(f[br.k] ? br.label(f[br.k].slice(1)) : br.everyLabel)}">${esc(f[br.k] ? br.label(f[br.k].slice(1)) : br.everyLabel)}${ic("chev")}</button>`).join("")}<button class="pick" aria-haspopup="menu" aria-expanded="false" type="button" data-brick="btri" aria-label="Sort: ${DRAFT_SORTS[f.dSort]}" ${list.length ? "" : "hidden"}>${DRAFT_SORTS[f.dSort]}${ic("chev")}</button><span class="n" role="status">${plur(list.length, "draft")}</span></div></div>`;
  const activeFilters = DRAFT_FILTERS.filter(br => f[br.k]).map(br => `<button type="button" data-clear-b="${br.k}" aria-label="Remove filter ${br.name}: ${esc(br.label(f[br.k].slice(1)))}">${br.name}: ${esc(br.label(f[br.k].slice(1)))} ${ic("x", 12)}</button>`);
  if (f.dSearch.trim()) activeFilters.push(`<button type="button" data-clear-b="dSearch" aria-label="Clear the search">“${esc(f.dSearch.trim())}” ${ic("x", 12)}</button>`);
  if (activeFilters.length) h += `<div class="active-filters">${activeFilters.join("")}<button type="button" data-clear-b="all">Clear all</button></div>`;
  if (!list.length) return h + `<div class="empty">${activeFilters.length ? `No drafts match these filters.<button type="button" class="btn" data-clear-b="all">Clear all filters</button>` : f.dStatus === "a_valider" ? "Nothing to review. Tasks that produce drafts put them here." : "No drafts in this list."}</div>`;
  const groups = new Map();
  for (const b of list) { const k = `${b.task}/${b.run}`; if (!groups.has(k)) groups.set(k, []); groups.get(k).push(b); }
  for (const [k, bs] of groups) {
    h += `<div class="group-b"><div class="head"><h3><a href="#run/${esc(k)}">${esc(bs[0].task_name || bs[0].task)}</a></h3><span class="muted">${esc(projectName(bs[0].project))}</span><span class="muted">${dateText(bs[0].date)}</span></div><div class="drafts">${bs.map(draftCard).join("")}</div></div>`;
  }
  return h;
}
// what goes out with the post: images, carousel pages, video (files of the run) ----
const mediaUrl = (b, f) => `/api/media?task=${encodeURIComponent(b.task)}&run=${encodeURIComponent(b.run)}&f=${encodeURIComponent(f)}`;
const isImage = f => /\.(jpe?g|png|webp|gif)$/i.test(f);
function draftMedia(b) {
  if (!b.media?.length) return "";
  const img = b.media.filter(isImage), vid = b.media.filter(f => /\.(mp4|webm)$/i.test(f)), pdf = b.media.filter(f => /\.pdf$/i.test(f));
  const names = [img.length ? pdf.length ? plur(img.length, "carousel slide") : plur(img.length, "image") : "", vid.length ? plur(vid.length, "video") : ""].filter(Boolean).join(", ");
  return `<div class="media" data-media="${esc([b.task, b.run, b.id].join("/"))}"><div class="media-t"><span>Attached to the post: ${names || plur(pdf.length, "document")}</span>${pdf.map(f => `<a href="${esc(mediaUrl(b, f))}" target="_blank" rel="noopener">Open PDF ${ic("ext", 12)}</a>`).join("")}</div>
    ${vid.map(f => `<video controls playsinline preload="metadata" src="${esc(mediaUrl(b, f))}" aria-label="Video of the post"></video>`).join("")}
    ${img.length ? `<div class="strip">${img.map((f, i) => `<button type="button" data-view="${i}" aria-label="Enlarge ${pdf.length ? "slide" : "image"} ${i + 1} of ${img.length}"><img src="${esc(mediaUrl(b, f))}" alt="" loading="lazy"></button>`).join("")}</div>` : ""}</div>`;
}
function viewer(button) {
  const dlg = $("#dlg"), srcs = $$("img", button.closest(".strip")).map(i => i.src);
  let i = +button.dataset.view;
  S.returnFocus = button;
  dlg.innerHTML = `<div class="dlg viewer"><div class="top"><h2 id="dlg-title" role="status"></h2><button class="btn ghost" data-close aria-label="Close">${ic("x")}</button></div><img alt="">${srcs.length > 1 ? `<div class="foot"><button class="btn" type="button" data-step="-1">Previous</button><button class="btn" type="button" data-step="1">Next</button></div>` : ""}</div>`;
  const goTo = n => { i = Math.max(0, Math.min(srcs.length - 1, n)); $("img", dlg).src = srcs[i]; const l = `${i + 1} of ${srcs.length}`; $("#dlg-title").textContent = l; $("img", dlg).alt = `Image ${l}`; $$("[data-step]", dlg).forEach(b => { b.disabled = i + +b.dataset.step < 0 || i + +b.dataset.step >= srcs.length; }); };
  $$("[data-step]", dlg).forEach(b => b.addEventListener("click", () => goTo(i + +b.dataset.step)));
  $(".viewer", dlg).addEventListener("keydown", e => { if (e.key === "ArrowLeft") goTo(i - 1); if (e.key === "ArrowRight") goTo(i + 1); });
  goTo(i); dlg.showModal();
}
function draftCard(b) {
  const key = `${b.task}/${b.run}/${b.id}`, text = S.edits[key] ?? b.text, frozen = b.status === "publie";
  const edited = text !== b.proposed;
  const more = [];
  if (b.status === "a_valider") {
    if (likeable(b)) more.push({value: "like_only", label: "Like only"});
    if (b.ref) more.push({value: "stop", label: "Stop conversation"});
    if (edited) more.push({value: "initial", label: "Restore proposed text"});
  } else if (!frozen && edited) more.push({value: "initial", label: "Restore proposed text"});
  const actions = b.status === "a_valider"
    ? `<button class="btn" data-b="approve">${ic("check", 14)}${b.like ? "Approve reply + like" : "Approve"}</button><button class="btn bad" data-b="reject">Reject</button><button class="btn ghost" data-b="copy">${ic("copy", 14)}Copy</button>`
    : frozen ? `<button class="btn ghost" data-b="copy">${ic("copy", 14)}Copy</button>`
    : `${edited ? `<button class="btn" data-b="edit">Save text</button>` : ""}<button class="btn" data-b="restore">Back to review</button><button class="btn ghost" data-b="copy">${ic("copy", 14)}Copy</button>`;
  const moreBtn = more.length ? `<button class="btn ghost" type="button" data-more="draft" data-like="${likeable(b) ? 1 : 0}" data-stop="${b.ref ? 1 : 0}" data-restore="${edited ? 1 : 0}" aria-haspopup="menu" aria-expanded="false" aria-label="More actions" title="More actions">${ic("more", 16)}</button>` : "";
  return `<article class="draft ${esc(b.status)}" data-key="${esc(key)}"><div class="top"><b>${esc(draftTitle(b.title) || "Draft " + b.id)}</b>${b.kind ? `<span class="chip kind ${b.kind === "post" ? "" : /message/i.test(kindName(b.kind)) ? "n-msg" : /repl/i.test(kindName(b.kind)) ? "n-reply" : "n-comment"}">${esc((S.state.kinds || {})[b.kind] || b.kind)}</span>` : ""}${b.platform ? `<span class="chip">${esc(b.platform)}</span>` : ""}${pill(...(b.stopped ? ["idle", "Conversation stopped"] : DRAFT_PILLS[b.status] || DRAFT_PILLS.to_review))}${externalLink(b.link) ? `<a class="open" href="${esc(b.link)}" target="_blank" rel="noopener">Open ${ic("ext", 12)}</a>` : ""}</div>
    ${draftMedia(b)}${conversation(b, text, frozen, edited)}
    <div class="foot">${actions}${moreBtn}<span class="info${tooLong(text, b.limit) ? " over" : ""}" data-limit="${b.limit || ""}">${lengthNote(text, b.limit)}</span></div></article>`;
}
// ---- the exchange as bubbles: the draft's `fil` field ----
const likeable = b => !!b.likeable && b.status !== "rejete";
const HEART = '<svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true"><path d="M12 20.5s-7.5-4.6-9.3-9.2C1.5 8.2 3.4 4.5 7 4.5c2.1 0 3.6 1.2 5 3 1.4-1.8 2.9-3 5-3 3.6 0 5.5 3.7 4.3 6.8-1.8 4.6-9.3 9.2-9.3 9.2z"/></svg>';
function heartButton(b) {
  if (!likeable(b) && !b.liked) return "";
  const on = !!(b.like || b.liked), done = b.liked || b.status === "publie" || (b.status === "valide" && b.no_reply);
  const title = b.liked ? "Liked" : on ? (done ? "Will be liked at the next send" : "Will be liked when approved: tap to cancel") : "Like this " + (/message/i.test(kindName(b.kind)) ? "message" : "comment");
  return `<button type="button" class="heart${on ? " on" : ""}${b.liked ? " done" : ""}" ${done ? "disabled" : `data-b="${on ? "unlike" : "like"}"`} aria-pressed="${on}" aria-label="${esc(title)}" title="${esc(title)}">${HEART}<span>${b.liked ? "Liked" : "Like"}</span></button>`;
}
function bulle(m, isLast, b) {
  const who = m.from === "nous" ? "You" : m.author || "Them";
  const long = !isLast && m.text.length > 280;
  return `<div class="bubble ${m.from === "nous" ? "us" : "them"}${isLast ? " target" : ""}"><div class="who"><span>${esc(who)}</span>${m.date ? `<span>${esc(m.date)}</span>` : ""}</div><div class="txt${long ? " folded" : ""}"${long ? ' role="button" tabindex="0" aria-expanded="false" title="Show the whole message"' : ""}><span class="c">${esc(m.text)}</span></div>${isLast && b ? heartButton(b) : ""}</div>`;
}
// what the context says beyond the bubbles: the lines that only repeat a message of the thread are left out
function draftDetails(b) {
  let c = b.context || "";
  const texts = b.thread.map(m => m.text).filter(Boolean);
  for (const t of texts) if (t.includes("\n")) c = c.split(t).join("\u0000");
  const repeats = l => /\u0000"?\s*$/.test(l) || texts.some(t => l.endsWith(t) || l.endsWith(`${t}"`));
  const rest = c.split("\n").filter(l => l !== "Conversation:" && !repeats(l)).join("\n").split("\u0000").join("\u2026").trim();
  return rest ? `<details class="details"><summary class="muted">Details</summary><blockquote>${esc(rest)}</blockquote></details>` : "";
}
function conversation(b, text, frozen, edited) {
  const noReply = b.no_reply && b.status !== "a_valider";
  const replyBox = `<div class="bubble us reply${noReply ? " without" : ""}"><label class="f"><span>${b.kind === "post" ? "Post text" : "Your reply"}${noReply ? " (not sent: like only)" : b.status === "a_valider" ? " (draft)" : ""}${edited ? ", edited" : ""}</span><textarea data-text rows="3" ${frozen ? "readonly" : ""} aria-label="Draft text">${esc(text)}</textarea></label></div>`;
  if (!b.thread?.length) return (b.context ? `<blockquote>${esc(b.context)}</blockquote>` : "") + heartButton(b) + replyBox;
  return `<div class="conv">${b.thread.map((m, i) => bulle(m, i === b.thread.length - 1, b)).join("")}${replyBox}</div>`
    + draftDetails(b);
}
// length counted like a sending script (a single line); over the draft's limit, Approve is refused
const textLength = t => t.split(/\s+/).filter(Boolean).join(" ").length;
const tooLong = (t, lim) => !!lim && textLength(t) > lim;
const lengthNote = (t, lim) => lim ? `${textLength(t)} / ${lim} characters${textLength(t) > lim ? ", too long to approve" : ""}` : plur(t.length, "character");

// ---- History ---------------------------------------------------------------------------------------------------------
function historyView() {
  const f = S.f, q = f.hSearch.trim().toLowerCase();
  const filter = j => (f.hStatus === "all" || (f.hStatus === "failures" ? ["echec", "delai", "interrompu"].includes(j.status) : j.status === f.hStatus)) && (!q || (j.name + " " + j.summary).toLowerCase().includes(q));
  const list = S.state.runs.filter(filter);
  let h = title("History", "", "", "", "Every run of a Routines task: duration, cost, result and log.");
  h += `<div class="filters"><div class="seg" role="group" aria-label="Status">${[["all", "All"], ["ok", "Succeeded"], ["failures", "Failures"], ["en_cours", "Running"]].map(([v, l]) => `<button type="button" class="${f.hStatus === v ? "on" : ""}" data-f="hStatus" data-v="${v}" aria-pressed="${f.hStatus === v}">${l}</button>`).join("")}</div>
    <input type="search" id="hSearch" placeholder="Search tasks or results" value="${esc(f.hSearch)}" aria-label="Search the history" enterkeyhint="search" autocomplete="off"><span class="n" role="status" title="The latest 300 runs, plus every failure of the last 7 days">${f.hStatus === "all" && !q && list.length > 300 ? `latest 300 runs + ${plur(list.length - 300, "older failure")}` : plur(list.length, "run")}</span></div>`;
  if (!list.length) return h + `<div class="empty">${S.state.runs.length ? `No runs match.<button class="btn" data-clear-h="1">Clear filters</button>` : "No runs yet. Run a task from the Schedule.<a class=\"btn\" href=\"#schedule\">Open Schedule</a>"}</div>`;
  h += `<div class="rows"><div class="row header-row l-run"><div>Task</div><div>Start</div><div>Duration</div><div>Cost</div><div>Status</div></div>${list.slice(0, f.hCount).map(runRow).join("")}</div>`;
  if (list.length > f.hCount) h += `<div style="text-align:center;margin-top:14px"><button class="btn" data-act="more">Show 50 more (${list.length - f.hCount} remaining)</button></div>`;
  return h;
}

// ---- One task -----------------------------------------------------------------------------------------------------------
async function taskView(id) {
  const [d, mo] = await Promise.all([api(`/api/task?id=${encodeURIComponent(id)}`), engines().catch(() => null)]);
  const t = d.sheet, view = S.state.tasks.find(x => x.id === id) || {};
  const state = d.problems.length ? pill("bad", "Task file rejected") : view.running ? pill("run", "Running") : d.paused ? pill("idle", "Paused") : !t.active ? pill("idle", t.waiting ? "Waiting" : "Inactive") : view.asleep ? pill("idle", "Asleep") : pill("ok", "Active");
  const sub = `${state}${t.description ? `<span>${esc(t.description)}</span>` : ""}`;
  let h = title(t.name, sub,
    `<button class="btn pri" data-act="run" data-id="${esc(id)}" ${unavailable(blockedReason({...view, problems: d.problems, waiting: t.waiting}))}>${ic("play", 14)}Run now</button>${t.active ? `<button class="btn" data-act="${d.paused ? "resume" : "pause"}" data-id="${esc(id)}">${d.paused ? "Resume" : "Pause"}</button>` : ""}`,
    `<a href="#schedule">Schedule</a>${ic("chevr", 12)}<span>${esc(t.name)}</span>`);
  if (d.problems.length) h += `<div class="alerts"><div class="alert severe">${alertIcon("xcircle")}<div><b>This task file is not run by the schedule</b><div class="det">${esc(d.problems.join("; "))}</div></div></div></div>`;
  if (t.waiting) h += `<div class="alerts" style="margin-top:10px"><div class="alert attention">${alertIcon("alert")}<div><b>Waiting</b><div class="det">${esc(t.waiting)}</div></div></div></div>`;
  if (view.asleep) h += `<div class="alerts" style="margin-top:10px"><div class="alert info">${alertIcon("info")}<div><b>Asleep: nothing to do right now</b><div class="det">${esc(view.asleep)}. It checks at each scheduled time and runs again by itself as soon as there is something to do.</div></div></div></div>`;
  const field = (l, v, s = "", cls = "") => `<div class="field ${cls}"><div class="l">${l}</div><div class="v">${v}${s ? `<small>${s}</small>` : ""}</div></div>`;
  h += `<section><div class="grid two">
    ${field("When", esc(view.when_text || t.when || "not scheduled"), esc(t.when || ""))}
    ${field("Next runs", d.next_runs.length && t.active && !d.paused && !view.asleep ? d.next_runs.map(p => esc(dateText(p))).join("<br>") : esc(d.paused ? "paused" : !t.active ? "inactive" : view.asleep ? "when there is something to do" : "none planned"))}
    ${field("Engine", esc(view.engine_text || engineLabel(mo, t.engine)), t.engine === "browsie" ? esc(`profile ${t.profile || "?"}${Array.isArray(t.sites) && t.sites.length ? " / " + t.sites.join(", ") : ""}`) : "")}
    ${field("Project", esc(t.project || t.group || "none"), esc(t.directory || t.dossier || ""))}
    ${field("Output", esc({resultat: "A result to read", brouillons: "Drafts to review"}[t.output] || t.output))}
    ${field("Telegram", esc({echec: "Only on failure", toujours: "Every run", jamais: "Never"}[t.notify] || t.notify), "Drafts to review are always reported")}
    ${field("Time limit", `${esc(t.time_limit)} min`)}
    ${field("Task file", `<code title="edit it in the repository, then run routines apply">tasks/${esc(id)}.toml</code>`, "", "wide")}</div></section>`;
  if (t.instructions) h += `<section><div class="head"><h2>Instructions</h2></div><pre class="text">${esc(t.instructions)}</pre></section>`;
  if (t.command) h += `<section><div class="head"><h2>Command</h2></div><pre class="text">${esc(Array.isArray(t.command) ? t.command.join(" ") : t.command)}</pre></section>`;
  h += `<section><div class="head"><h2>Runs<span class="count-n">${d.runs.length}</span></h2></div>${d.runs.length ? `<div class="rows">${d.runs.map(runRow).join("")}</div>` : '<div class="empty">Never run.</div>'}</section>`;
  return h;
}

// ---- One run ----------------------------------------------------------------------------------------------------------
async function runView(id, p) {
  const j = await api(`/api/run?task=${encodeURIComponent(id)}&run=${encodeURIComponent(p)}`);
  const sub = `${runStatus(j)}<span>${esc(dateText(j.started))}</span><span>${j.status === "en_cours" ? `for ${duration(Math.round(Date.now() / 1000 - j.started))}` : esc(duration(j.duration))}</span>${j.cost == null ? "" : `<span>${cost(j, true)}</span>`}`;
  let h = title(j.name, sub,
    `<button class="btn" data-act="run" data-id="${esc(id)}" ${unavailable(j.status === "en_cours" ? "Already running" : "")}>Run again</button><a class="btn ghost" href="#task/${esc(id)}">The task</a>`,
    `<a href="#history">History</a>${ic("chevr", 12)}<a href="#task/${esc(id)}">${esc(j.name)}</a>${ic("chevr", 12)}<span>${esc(dateText(j.started))}</span>`);
  if (fixed(j)) h += `<div class="alerts"><div class="alert ok">${alertIcon("checkcircle")}<div><b>${esc(fixedText(j))}</b><div class="det">This run ${esc((STATUSES[j.status] || [, j.status])[1].toLowerCase())}: ${esc(j.explanation || j.summary || "see the log")}</div></div><div class="cs"><a class="btn" href="#run/${esc(j.task)}/${esc(j.settled_by.run)}">View the run that worked</a></div></div></div>`;
  else if (j.summary && j.status !== "ok") h += `<div class="alerts"><div class="alert ${j.status === "en_cours" || j.status === "limite" ? "info" : "severe"}">${alertIcon(j.status === "en_cours" ? "info" : j.status === "limite" ? "info" : "xcircle")}<div><b>${esc((STATUSES[j.status] || [, j.status])[1])}</b><div class="det">${esc(j.explanation || j.summary)}</div></div></div></div>`;
  if (externalLink(j.link)) h += `<p><a href="${esc(j.link)}" target="_blank" rel="noopener">Open the task in Browsie ${ic("ext", 12)}</a></p>`;
  h += `<section><div class="head"><h2>Result</h2></div>${j.result ? `<div class="md">${md(j.result)}</div>` : `<div class="empty">${j.status === "en_cours" ? "No result yet." : "No result written."}</div>`}</section>`;
  if (j.drafts?.length) h += `<section><div class="head"><h2>Drafts<span class="count-n">${j.drafts.length}</span></h2></div><div class="drafts">${j.drafts.map(b => draftCard({...b, task: id, run: p, task_name: j.name})).join("")}</div></section>`;
  h += `<section><details class="fold" ${j.status !== "ok" ? "open" : ""}><summary>Run log${j.log_cut ? " (last part only)" : ""}</summary><pre class="text">${esc(j.log || "empty")}</pre></details></section>`;
  return h;
}

// ---- Repairs -------------------------------------------------------------------------------------------------------------
async function repairsView() {
  const data = await api("/api/repairs");
  const list = data.repairs || [];
  let h = title("Repairs", "", "", "", "Headless alert repair runs (no tmux terminal); summaries are sent on Telegram.");
  if (!list.length) return h + `<section><div class="empty-inline">No headless repair logs yet</div></section>`;
  h += `<section><div class="rows">${list.map(r => {
    const dt = new Date((r.mtime || 0) * 1000).toLocaleString("en-GB", {day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit"});
    return `<div class="repair"><div class="rhead">${pill(r.running ? "run" : "ok", r.running ? "Running" : "Done")}<b>${esc(r.id)}</b><span class="rmeta"><span>${esc(dt)}</span><span>${Math.max(1, Math.round((r.size || 0) / 1024))} KB</span></span></div>
      <div class="rtitle">${esc(r.title || "")}</div>
      <details><summary>Log output</summary><pre>${esc(r.tail || "")}</pre></details></div>`;
  }).join("")}</div></section>`;
  return h;
}

// ---- Settings ------------------------------------------------------------------------------------------------------------
async function settings() {
  const mo = await engines(), r = mo.settings;
  let h = title("Settings", "", "", "", "The AI engines used by the routines, from your configuration.");
  h += `<section><div class="grid">
    <div class="field" title="A short answer, no tools."><div class="l">Read new-task sentences with</div><button class="pick block" aria-haspopup="menu" aria-expanded="false" data-menu="reading_engine">${esc(engineLabel(mo, r.reading_engine))}${ic("chev")}</button></div>
    <div class="field" title="Can be changed task by task."><div class="l">Engine for new tasks</div><button class="pick block" aria-haspopup="menu" aria-expanded="false" data-menu="default_engine">${esc(engineLabel(mo, r.default_engine) || "Not set")}${ic("chev")}</button></div>
    <div class="field" title="Failures and drafts to review; every run is set per task."><div class="l">Notifications</div><div class="v">${S.state.telegram ? "Telegram" : "Not connected"}</div><small>Failures and drafts to review</small></div>
    <div class="field"><div class="l">Local models</div><div class="v">${mo.engines.filter(m => m.family === "local").map(m => `<div class="model-row" title="${esc(m.label)}"><span>${esc(m.label.replace(/ \(local\)$/, "").split(/[(,:]/)[0].trim())}</span><small>${m.loaded ? "loaded" : "loaded on demand"}</small></div>`).join("") || "llama-swap is not responding"}<span class="url">${esc(r.local_url)}</span></div></div></div></section>`;
  h += chainsSection(mo.chains);
  const links = S.state.links || [];
  if (links.length) h += `<section class="outside-hub"><div class="head"><h2>Other tools</h2></div><div class="rows">${links.map(l => `<a class="row l-tool" href="${esc(l.url)}" target="_blank" rel="noopener"><div class="name">${esc(l.name)}</div><div class="cell">${esc(l.detail || "")}</div>${ic("ext", 14)}</a>`).join("")}</div></section>`;
  return h;
}

// A chain entry may end with a reasoning level: [model, level].
function chainSplit(models, entry) {
  for (const m of models) {
    if (entry === m.id) return [m, ""];
    const level = m.levels.find(l => entry === m.id + m.join + l);
    if (level) return [m, level];
  }
  return [null, ""];
}
const levelName = l => !l ? "Default reasoning" : l === "xhigh" ? "Extra high" : l[0].toUpperCase() + l.slice(1);
function chainsSection(c) {
  if (!c || !c.categories.length) return "";
  return `<section><div class="head"><h2>Model chains</h2></div>` + c.categories.map(cat => `<div class="chain">
    <div class="chain-head"><div><h3>${esc(cat.label)}</h3><small>${esc(cat.detail)}</small></div><button class="btn ghost" data-chain="${esc(cat.key)}" data-act="add">${ic("plus")}Add fallback</button></div>
    ${cat.entries.map((e, i) => {
      const [m, level] = chainSplit(c.models, e), at = `data-chain="${esc(cat.key)}" data-i="${i}"`, n = `model ${i + 1} of ${esc(cat.label)}`;
      return `<div class="step"><span class="num">${i + 1}</span>
        <button class="pick" ${at} data-act="model" aria-haspopup="menu" aria-expanded="false" aria-label="Choose ${n}">${esc(m ? `${m.label} (${m.group})` : e)}${ic("chev")}</button>
        ${m && m.levels.length ? `<button class="pick level" ${at} data-act="level" aria-haspopup="menu" aria-expanded="false" aria-label="Reasoning of ${n}">${esc(levelName(level))}${ic("chev")}</button>` : "<span></span>"}
        <span class="acts"><button class="btn ghost" ${at} data-act="up" aria-label="Move ${n} up" ${i ? "" : "disabled"}>${ic("up")}</button><button class="btn ghost" ${at} data-act="down" aria-label="Move ${n} down" ${i < cat.entries.length - 1 ? "" : "disabled"}>${ic("down")}</button><button class="btn ghost bad" ${at} data-act="remove" aria-label="Remove ${n}">${ic("x")}</button></span></div>`;
    }).join("") || '<p class="empty row-quiet">No model set.</p>'}
  </div>`).join("") + "</section>";
}
async function chainAction(b) {
  const c = (await engines()).chains, {chain: key, act} = b.dataset, i = Number(b.dataset.i);
  const list = [...c.categories.find(x => x.key === key).entries];
  const save = async () => {
    try { await api("/api/settings", {chains: {[key]: list}}); S.engines = null; toast("Setting saved"); await router(); $$(`[data-chain="${key}"][data-act="${act}"]`)[act === "add" ? 0 : i]?.focus(); } catch (e) { toast(e.message, true); }
  };
  const fresh = m => m.id + (m.default ? m.join + m.default : "");
  const choices = c.models.map(m => ({value: m.id, label: m.label, group: m.group}));
  if (act === "add") return menu(b, choices, v => { list.push(fresh(c.models.find(m => m.id === v))); save(); }, {filter: true});
  if (act === "remove") list.splice(i, 1);
  else if (act === "up" || act === "down") { const j = i + (act === "up" ? -1 : 1); [list[i], list[j]] = [list[j], list[i]]; }
  else {
    const [m, level] = chainSplit(c.models, list[i]);
    if (act === "model") return menu(b, choices, v => { list[i] = fresh(c.models.find(x => x.id === v)); save(); }, {value: m?.id, filter: true});
    const levels = m.join === "-" ? m.levels : ["", ...m.levels];
    return menu(b, levels.map(l => ({value: l, label: levelName(l)})), v => { list[i] = m.id + (v ? m.join + v : ""); save(); }, {value: level});
  }
  save();
}

// ---- new task --------------------------------------------------------------------------------------------------------
async function newTask(firstSentence = "") {
  const dlg = $("#dlg"), mo = await engines().catch(() => null);
  S.returnFocus = document.activeElement;
  dlg.innerHTML = `<form class="dlg" method="dialog" id="f-sentence"><div class="top"><h2 id="dlg-title">New task</h2><button class="btn ghost" type="button" data-close aria-label="Close">${ic("x")}</button></div>
    <label class="f"><span>Describe the task in one sentence</span><textarea id="sentence" rows="4" maxlength="4000" aria-describedby="sentence-err" placeholder="E.g. every Monday at 10:30, summarise the channel stats collected in the morning and notify me on Telegram">${esc(firstSentence)}</textarea></label>
    <div class="error" id="sentence-err" role="alert"></div>
    <div class="help">Read by ${esc(mo ? engineLabel(mo, mo.settings.reading_engine) : "the engine chosen in Settings")}. Nothing is created until you click Continue.</div>
    <div class="foot"><button class="btn ghost" type="button" data-main>Fill in manually</button><button class="btn" type="button" data-close>Cancel</button><button class="btn pri" type="submit" id="understand">Continue</button></div></form>`;
  dlg.showModal();
  $("#sentence").focus();
  $("#f-sentence").addEventListener("submit", async e => {
    e.preventDefault();
    const sentenceText = $("#sentence").value.trim(), b = $("#understand"), err = $("#sentence-err");
    if (!sentenceText) { err.textContent = "Describe the task first."; $("#sentence").setAttribute("aria-invalid", "true"); return; }
    b.disabled = true; b.innerHTML = '<span class="spinner"></span> Reading'; err.textContent = "";
    try { const r = await api("/api/sentence", {sentence: sentenceText}); sheetForm(r.sheet, r.warnings, sentenceText, r); }
    catch (x) { err.textContent = x.message; b.disabled = false; b.textContent = "Continue"; }
  });
  $("[data-main]", dlg).addEventListener("click", async () => {
    const m = await engines().catch(() => ({settings: {}}));
    sheetForm({name: "", when: "", engine: m.settings.default_engine || "", instructions: "", output: "resultat", notify: "echec", time_limit: 30}, [], $("#sentence").value);
  });
}
async function sheetForm(sheet, warnings, sentenceText, readInfo) {
  const dlg = $("#dlg"), mo = await engines();
  const F = {...sheet};
  const seg = (key, opts) => `<div class="seg" role="group">${opts.map(([v, l]) => `<button type="button" class="${F[key] === v ? "on" : ""}" data-seg="${key}" data-v="${v}" aria-pressed="${F[key] === v}">${l}</button>`).join("")}</div>`;
  const render = () => {
    const agents = F.engine === "browsie";
    dlg.innerHTML = `<form class="dlg" method="dialog" id="f-sheet"><div class="top"><h2 id="dlg-title">Check the task</h2><button class="btn ghost" type="button" data-close aria-label="Close">${ic("x")}</button></div>
      ${readInfo ? `<div class="help">Read by ${esc(readInfo.read_by)} in ${(readInfo.ms / 1000).toFixed(1)} s. Fix anything that looks wrong.</div>` : ""}
      ${warnings.length ? `<div class="warnings">${warnings.map(a => `<div>${esc(a)}</div>`).join("")}</div>` : ""}
      <div class="form">
        <label class="f"><span>Name</span><input type="text" id="c-name" value="${esc(F.name)}" maxlength="80" required autocomplete="off"></label>
        <label class="f"><span>When</span><input type="text" id="c-when" value="${esc(F.when)}" placeholder="Mon *-*-* 10:30 (Monday 10:30)" aria-describedby="c-when-txt" autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false"><small class="help" id="c-when-txt" role="status"></small></label>
        <div class="f"><span>Engine</span><button class="pick block" aria-haspopup="menu" aria-expanded="false" type="button" data-menu="f-engine">${esc(engineLabel(mo, F.engine))}${ic("chev")}</button></div>
        <div class="f"><span>Project</span><button class="pick block" aria-haspopup="menu" aria-expanded="false" type="button" data-menu="f-project">${esc(F.project || "None")}${ic("chev")}</button></div>
        ${agents ? `<div class="f"><span>Browsie profile</span><button class="pick block" aria-haspopup="menu" aria-expanded="false" type="button" data-menu="f-profile">${esc(F.profile || "Choose a profile")}${ic("chev")}</button></div>
          <label class="f"><span>Allowed sites (optional)</span><input type="text" id="c-sites" value="${esc((F.sites || []).join(", "))}" placeholder="tiktok.com, youtube.com" autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false"></label>` : ""}
        <label class="f wide"><span>Instructions</span><textarea id="c-instructions" rows="5">${esc(F.instructions)}</textarea></label>
        <div class="f wide"><span>What the task produces</span>${seg("output", [["resultat", "A result to read"], ["brouillons", "Drafts to review"]])}</div>
        <div class="f wide"><span>Notify me on Telegram</span>${seg("notify", [["echec", "On failure"], ["toujours", "Every run"], ["jamais", "Never"]])}</div>
        <label class="f"><span>Time limit (minutes)</span><input type="number" id="c-limit" min="1" max="600" inputmode="numeric" value="${esc(F.time_limit || 30)}"></label>
      </div>
      <div class="error" id="sheet-err" role="alert"></div>
      <div class="foot">${sentenceText ? '<button class="btn ghost" type="button" data-edit-sentence>Edit the sentence</button>' : ""}<button class="btn" type="button" data-close>Cancel</button><button class="btn pri" type="submit" id="create">Create</button></div></form>`;
    const q = $("#c-when"), txt = $("#c-when-txt");
    const readWhen = async () => {
      if (!q.value.trim()) { txt.textContent = "E.g. Mon *-*-* 10:30 (Monday 10:30), *-*-* 08:00 (every day at 08:00)"; return; }
      try { const r = await api(`/api/when?q=${encodeURIComponent(q.value)}`); txt.textContent = `${r.text}. Next: ${r.next_runs.map(p => dateText(p)).join(", ")}`; q.removeAttribute("aria-invalid"); }
      catch (e) { txt.textContent = e.message; q.setAttribute("aria-invalid", "true"); }
    };
    q.addEventListener("input", () => { clearTimeout(readWhen.t); readWhen.t = setTimeout(readWhen, 350); });
    readWhen();
    const keep = () => {
      F.name = $("#c-name").value; F.when = q.value; F.instructions = $("#c-instructions").value; F.time_limit = parseInt($("#c-limit").value, 10) || 30;
      if ($("#c-sites")) F.sites = $("#c-sites").value.split(/[\s,]+/).filter(Boolean);
    };
    $$("[data-seg]", dlg).forEach(b => b.addEventListener("click", () => { keep(); F[b.dataset.seg] = b.dataset.v; render(); }));
    $("[data-menu=f-engine]", dlg).addEventListener("click", e => menu(e.currentTarget, engineItems(mo, true), v => { keep(); F.engine = v; render(); $("[data-menu=f-engine]", dlg).focus(); }, {value: F.engine}));
    $("[data-menu=f-project]", dlg).addEventListener("click", e => menu(e.currentTarget, [{value: "", label: "None"}, ...mo.projects.map(p => ({value: p, label: p, group: p.split("/")[0]}))], v => { keep(); F.project = v; render(); $("[data-menu=f-project]", dlg).focus(); }, {filter: true, value: F.project || ""}));
    $("[data-menu=f-profile]", dlg)?.addEventListener("click", e => menu(e.currentTarget, mo.profiles.map(p => ({value: p, label: p})), v => { keep(); F.profile = v; render(); $("[data-menu=f-profile]", dlg).focus(); }, {filter: mo.profiles.length > 8, value: F.profile}));
    $("[data-edit-sentence]", dlg)?.addEventListener("click", () => newTask(sentenceText));
    $("#f-sheet").addEventListener("submit", async e => {
      e.preventDefault(); keep();
      const b = $("#create"), err = $("#sheet-err");
      b.disabled = true; b.innerHTML = '<span class="spinner"></span> Creating'; err.textContent = "";
      const payload = {name: F.name, when: F.when, engine: F.engine, instructions: F.instructions, project: F.project || "", output: F.output, notify: F.notify, time_limit: F.time_limit};
      if (F.engine === "browsie") { payload.profile = F.profile || ""; payload.sites = F.sites || []; }
      try {
        const r = await api("/api/create", {sheet: payload});
        dlg.close(); toast(`Task “${F.name}” created and scheduled`);
        await load(true); location.hash = `#task/${r.id}`; router();
      } catch (x) { err.textContent = x.message; b.disabled = false; b.textContent = "Create"; }
    });
  };
  render();
  if (!isTouch()) $("#c-name").focus(); else $("[data-close]", dlg)?.focus({preventScroll: true});
}

// ---- actions -----------------------------------------------------------------------------------------------------------
function wire(view) {
  $$("[data-href]", view).forEach(el => {
    el.addEventListener("click", e => { if (!e.target.closest("button,a")) location.hash = el.dataset.href; });
    el.addEventListener("keydown", e => { if (e.target === el && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); location.hash = el.dataset.href; } });
  });
  $$("[data-f]", view).forEach(b => b.addEventListener("click", () => { S.f[b.dataset.f] = b.dataset.v; Promise.resolve(router()).then(() => $$("[data-f]").find(x => x.dataset.f === b.dataset.f && x.dataset.v === b.dataset.v)?.focus()); }));
  $$(".bubble .txt.folded", view).forEach(t => {
    const toggleOpen = () => {
      t.classList.toggle("opened");
      const open = t.classList.contains("opened");
      t.setAttribute("aria-expanded", String(open));
      t.title = open ? "Show less" : "Show the whole message";
    };
    t.addEventListener("click", toggleOpen);
    t.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggleOpen(); } });
  });
  $$("[data-clear-b]", view).forEach(b => b.addEventListener("click", () => {
    const k = b.dataset.clearB;
    for (const c of k === "all" ? ["dSearch", ...DRAFT_FILTERS.map(br => br.k)] : [k]) S.f[c] = "";
    router().then(() => $("[data-f=dProject]")?.focus());
  }));
  $$("[data-brick]", view).forEach(b => b.addEventListener("click", () => {
    const k = b.dataset.brick, br = DRAFT_FILTERS.find(x => x.k === k);
    menu(b, br ? brickItems(br) : Object.entries(DRAFT_SORTS).map(([value, label]) => ({value, label})),
      v => { S.f[k] = v; router().then(() => $(`[data-brick=${k}]`)?.focus()); }, {value: S.f[k], filter: !!br && filterChoices(br).length > 10});
  }));
  $$("[data-failures]", view).forEach(a => a.addEventListener("click", () => { S.f.hStatus = "failures"; }));
  $$("[data-clear]", view).forEach(b => b.addEventListener("click", () => {
    const k = b.dataset.clear;
    if (k === "all") Object.assign(S.f, {src: "all", state: "all", ai: "all", q: ""}); else S.f[k] = k === "q" ? "" : "all";
    router();
  }));
  $$("[data-clear-h]", view).forEach(b => b.addEventListener("click", () => { S.f.hStatus = "all"; S.f.hSearch = ""; router(); }));
  for (const [id, key] of [["q", "q"], ["hSearch", "hSearch"], ["dSearch", "dSearch"]]) {
    const c = $("#" + id, view);
    if (c) c.addEventListener("input", () => { clearTimeout(c.t); c.t = setTimeout(() => { S.f[key] = c.value; const pos = c.selectionStart; router().then(() => { const n = $("#" + id); n?.focus(); n?.setSelectionRange(pos, pos); }); }, 200); });
  }
  $$("[data-menu=reading_engine],[data-menu=default_engine]", view).forEach(b => b.addEventListener("click", async () => {
    const mo = await engines(), k = b.dataset.menu;
    menu(b, engineItems(mo, false), async v => {
      try { await api("/api/settings", {[k]: v}); S.engines = null; toast("Setting saved"); router(); } catch (e) { toast(e.message, true); }
    }, {value: mo.settings[k]});
  }));
  $$("[data-chain]", view).forEach(b => b.addEventListener("click", () => chainAction(b)));
  $$("[data-more=draft]", view).forEach(b => b.addEventListener("click", () => {
    const items = [];
    if (b.dataset.like === "1") items.push({value: "like_only", label: "Like only"});
    if (b.dataset.stop === "1") items.push({value: "stop", label: "Stop conversation"});
    if (b.dataset.restore === "1") items.push({value: "initial", label: "Restore proposed text"});
    menu(b, items, v => draftAction(b, v));
  }));
  $$("textarea[data-text]", view).forEach(t => {
    const auto = () => { t.style.height = "auto"; t.style.height = Math.min(420, t.scrollHeight + 2) + "px"; };
    auto();
    t.addEventListener("input", () => { auto(); const a = t.closest("[data-key]"); S.edits[a.dataset.key] = t.value; const i = $(".info", a), lim = +i.dataset.limit || 0; i.textContent = lengthNote(t.value, lim); i.classList.toggle("over", tooLong(t.value, lim)); });
  });
}
document.addEventListener("click", async e => {
  const show = e.target.closest("[data-view]");
  if (show) return viewer(show);
  const b = e.target.closest("[data-act],[data-b],[data-close]");
  if (!b) return;
  if (b.matches("[data-close]")) { $("#dlg").close(); return; }
  if (b.getAttribute("aria-disabled") === "true") { toast(b.dataset.reason || "Unavailable right now"); return; }
  if (b.dataset.b) return draftAction(b);
  const act = b.dataset.act, id = b.dataset.id;
  if (act === "reload" || act === "refresh") { b.disabled = true; await load(true); router(); return; }
  if (act === "new-task") return newTask();
  if (act === "more") { S.f.hCount += 50; return router(); }
  if (act === "log") {
    const dlg = $("#dlg"); S.returnFocus = b;
    dlg.innerHTML = `<div class="dlg"><div class="top"><h2 id="dlg-title">${esc(b.dataset.name)}</h2><button class="btn ghost" data-close aria-label="Close">${ic("x")}</button></div><div class="help">${esc(b.dataset.unit)}, last 300 lines${b.dataset.command ? `<br>Command: <code>${esc(b.dataset.command)}</code>` : ""}</div><pre class="text">Loading</pre></div>`;
    dlg.showModal();
    try { $("pre", dlg).textContent = (await api(`/api/log?unit=${encodeURIComponent(b.dataset.unit)}`)).log; } catch (x) { $("pre", dlg).textContent = x.message; }
    return;
  }
  if (act === "run" && isTouch() && b.dataset.confirm !== "1") {
    // on touch, "Run" starts a real agent: a second tap confirms (a sliding finger starts nothing)
    const name = b.getAttribute("aria-label");
    b.dataset.label = b.innerHTML; b.dataset.confirm = "1"; b.dataset.since = Date.now(); b.classList.add("confirm"); b.textContent = "Confirm";
    if (name) { b.dataset.name = name; b.setAttribute("aria-label", name.replace(/^Run/, "Confirm running")); }
    toast("Tap Confirm to run the task");
    b.t = setTimeout(() => { cancelConfirm(b); b.innerHTML = b.dataset.label || b.innerHTML; delete b.dataset.label; }, 4000);
    return;
  }
  if (act === "run" && b.dataset.confirm === "1" && Date.now() - Number(b.dataset.since || 0) < 600) return;   // double tap
  if (act === "hide") {
    const everyLabel = async yes => { for (const run of b.dataset.p.split(",")) await api("/api/alert", {task: id, run, hide: yes}); }, name = b.closest(".alert")?.querySelector("b")?.textContent || "Alert";
    b.disabled = true;
    try {
      await everyLabel(true);
      toast(`Hidden: ${name}`, false, async () => {
        try { await everyLabel(false); toast("Alert restored"); await load(); router(); }
        catch (x) { toast(x.message, true); }
      });
      await load(); router();
    } catch (x) { toast(x.message, true); b.disabled = false; }
    return;
  }
  if (["run", "pause", "resume", "hermes-pause", "hermes-resume"].includes(act)) {
    clearTimeout(b.t);
    const before = b.dataset.label || b.innerHTML;
    cancelConfirm(b); delete b.dataset.label;
    b.disabled = true; b.innerHTML = '<span class="spinner"></span>';
    try {
      if (act === "run") { await api("/api/launch", {id}); toast("Started: the run appears in a few seconds"); }
      else if (act.startsWith("hermes-")) {
        const paused = act === "hermes-pause";
        await api("/api/hermes/pause", {id, paused});
        toast(paused ? "Hermes job paused" : "Hermes job resumed");
      } else {
        await api("/api/pause", {id, paused: act === "pause"});
        toast(act === "pause" ? "Paused: the schedule no longer runs it" : "Resumed: scheduled again");
      }
      setTimeout(async () => { await load(); router(true); }, act === "run" ? 1500 : 200);
    } catch (x) { toast(x.message, true); b.disabled = false; b.innerHTML = before; }
  }
});
function cancelConfirm(b) {
  delete b.dataset.confirm; delete b.dataset.since; b.classList.remove("confirm");
  if (b.dataset.name) { b.setAttribute("aria-label", b.dataset.name); delete b.dataset.name; }
}
async function draftAction(b, action = b.dataset.b) {
  const card = b.closest("[data-key]"), [task, run, id] = card.dataset.key.split("/"), t = $("textarea", card);
  if (action === "copy") { try { await navigator.clipboard.writeText(t.value); toast("Copied"); } catch { t.select(); toast("Text selected: copy it with Ctrl+C or your phone's menu"); } return; }
  if (action === "initial") {
    const br = S.state.drafts.find(x => `${x.task}/${x.run}/${x.id}` === card.dataset.key);
    if (br) { t.value = br.proposed; S.edits[card.dataset.key] = br.proposed; t.dispatchEvent(new Event("input")); }
    return;
  }
  if (action === "like" || action === "unlike") {   // the like: nothing else changes (the typed text stays)
    try { await api("/api/draft", {task, run, id, action}); await load(); router(); }
    catch (x) { toast(x.message, true); b.disabled = false; }
    return;
  }
  b.disabled = true;
  try {
    await api("/api/draft", {task, run, id, action, text: t.value});
    delete S.edits[card.dataset.key];
    const title = $(".top b", card)?.textContent || "Draft";
    const undoIt = ["approve", "like_only", "reject", "stop"].includes(action) ? async () => {
      try { await api("/api/draft", {task, run, id, action: "restore"}); toast(`“${title}” back to review`); await load(); router(); }
      catch (x) { toast(x.message, true); }
    } : null;
    toast(`${{approve: "Approved", like_only: "Approved as a like only", reject: "Rejected", stop: "Conversation stopped, nothing more will be prepared for it", restore: "Back to review", edit: "Text saved"}[action]}: ${title}`, false, undoIt);
    await load(); router();
  } catch (x) { toast(x.message, true); b.disabled = false; }
}
$("#dlg").addEventListener("close", () => { closeMenu(); S.returnFocus?.focus?.(); });
$("#dlg").addEventListener("keydown", e => { if (e.key === "Escape" && menu.open) { e.preventDefault(); closeMenu(); } });
$("#new-task").addEventListener("click", () => newTask());
$("#theme").addEventListener("click", () => {
  const darkSystem = matchMedia("(prefers-color-scheme: dark)").matches, cur = document.documentElement.dataset.theme || (darkSystem ? "dark" : "light");
  const t = cur === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = t;
  try { localStorage.setItem("routines-theme", t); } catch {}
  window.barColor?.();
});
// phone keyboard: the window height drops while a field has focus (interactive-widget=resizes-content)
const screenSize = {h: innerHeight, l: innerWidth};
function followKeyboard() {
  if (innerWidth !== screenSize.l) { screenSize.l = innerWidth; screenSize.h = innerHeight; }   // rotation: new reference
  screenSize.h = Math.max(screenSize.h, innerHeight);
  const field = /^(INPUT|TEXTAREA)$/.test(document.activeElement?.tagName || "");
  document.documentElement.classList.toggle("keyboard", field && innerHeight < screenSize.h - 150);
}
addEventListener("resize", followKeyboard);
document.addEventListener("focusout", () => setTimeout(followKeyboard, 0));
// open menu: repositioned when the screen changes (phone keyboard, rotation) or when scrolling under it
addEventListener("resize", () => menu.place?.());
window.visualViewport?.addEventListener("resize", () => menu.place?.());
document.addEventListener("scroll", e => { if (menu.open && !menu.open.contains(e.target)) menu.place?.(); }, true);
addEventListener("hashchange", () => { if (redirect()) return; closeMenu(); router(); $("#view").focus({preventScroll: true}); scrollTo(0, 0); });
addEventListener("focus", async () => { await load(); router(true); });
setInterval(async () => { if (document.visibilityState === "visible") { await load(); router(true); } }, 10000);
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
(async () => { await load(); router(); })();
