// Theme applied before first paint (no light-then-dark flash). Separate file: the CSP refuses inline scripts.
try { const t = localStorage.getItem("routines-theme"); if (t) document.documentElement.dataset.theme = t; } catch (e) {}
// Phone status bar (theme-color): the page background colour, including when the button forces a theme.
function couleurBarre() {
  const force = document.documentElement.dataset.theme;
  document.querySelectorAll('meta[name="theme-color"]').forEach(m => {
    const sombre = force ? force === "dark" : (m.media || "").includes("dark");
    m.content = sombre ? "#000000" : "#f5f5f7";
  });
}
couleurBarre();
// Framed by a hub page (ROUTINES_FRAME, given as HUB by the server): class in-hub, and the hub sets the theme.
if (HUB && window.top !== window) document.documentElement.classList.add("in-hub");
addEventListener("message", e => {
  if (e.origin !== HUB || !e.data || e.data.hub !== "theme") return;
  const t = e.data.theme;
  if (t === "light" || t === "dark") document.documentElement.dataset.theme = t; else delete document.documentElement.dataset.theme;
  couleurBarre();
});
if (HUB && window.top !== window) parent.postMessage({hub: "ready"}, HUB);
