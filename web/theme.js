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
