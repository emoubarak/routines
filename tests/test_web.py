"""Static contracts of the page: neutral tokens, SVG icons, keyboard picker, touch targets, states and copy."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
NO_GLYPHS = ("\u2014\u2715\u2716\u2717\u2718\u22ef\u22ee\U0001f514\u25b8\u25be\u25b9\u25bb\u25c0\u25b6"
             "\u26a1\U0001f680\u2728\U0001f389\U0001f525\U0001f4a1\U0001f3af\U0001f4cc\U0001f6e0\u2699"
             "\U0001f3e0\U0001f4e5\U0001f4e4\U0001f4b0\U0001f4c8\U0001f4c9\U0001f5d1\U0001f50d\U0001f50e"
             "\U0001f441\u2713\u00d7\u2197\u203a")


def contrast(a: str, b: str) -> float:
    def lum(h: str) -> float:
        h = h.lstrip("#")
        r, g, bl = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
        f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4  # noqa: E731
        return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(bl)
    high, low = sorted((lum(a), lum(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def token_block(css: str, header: str) -> dict:
    start = css.index(header)
    block = css[start:css.index("\n}", start)]
    return dict(re.findall(r"--([\w-]+)\s*:\s*([^;]+);", block))


class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (WEB / "index.html").read_text()
        cls.js = (WEB / "app.js").read_text()
        cls.css = (WEB / "style.css").read_text()
        cls.theme = (WEB / "theme.js").read_text()
        cls.sw = (WEB / "sw.js").read_text()

    def test_neutral_tokens_and_theme_colors(self):
        light = token_block(self.css, ":root{")
        dark = token_block(self.css, ':root[data-theme="dark"]{')
        self.assertEqual((light["bg"], light["card"]), ("#f5f5f6", "#ffffff"))
        self.assertEqual((dark["bg"], dark["card"], dark["side"]), ("#141414", "#1a1a1a", "#141414"))
        self.assertEqual((light["action"], light["action-ink"]), ("#1a1a1a", "#ffffff"))
        self.assertEqual((dark["action"], dark["action-ink"]), ("#f0f0f0", "#141414"))
        self.assertNotIn("#000000", self.css)
        self.assertIn("#141414", self.html)
        self.assertIn("#f5f5f6", self.html)
        self.assertIn("#141414", self.theme)
        self.assertNotIn("apple-ui", self.html)
        self.assertNotIn('"/apple-ui.css"', (ROOT / "routines_core" / "server.py").read_text())

    def test_text_tokens_contrast(self):
        for header in (":root{", ':root[data-theme="dark"]{'):
            t = token_block(self.css, header)
            for fg in ("text", "muted", "faint"):
                for bg in ("bg", "card", "side"):
                    self.assertGreaterEqual(contrast(t[fg], t[bg]), 4.5, f"{header} --{fg} on --{bg}")
            for role in ("accent", "ok", "warn", "danger"):
                self.assertGreaterEqual(contrast(t[role], t["bg"]), 4.5, f"{header} --{role}")

    def test_single_svg_icon_set_no_glyphs_or_native_controls(self):
        for name, text in (("index.html", self.html), ("app.js", self.js), ("style.css", self.css), ("theme.js", self.theme), ("sw.js", self.sw)):
            self.assertFalse([c for c in NO_GLYPHS if c in text], f"glyph icon in {name}")
            self.assertNotIn("·", text, name)
        self.assertNotRegex(self.html + self.js, r"<select\b")
        self.assertNotRegex(self.html + self.js, r"<input\b[^>]*type\s*=\s*['\"]?file")
        self.assertIn('stroke-width:1.6', self.css)
        self.assertIn('aria-hidden="true"', self.js)
        icons = set(re.findall(r"^\s*['\"]?([\w-]+)['\"]?\s*:\s*'<(?:path|rect|circle)", self.js, re.M))
        names = set(re.findall(r'(?:ic|alertIcon)\("([\w-]+)"', self.js))
        self.assertTrue(names)
        self.assertEqual(names - icons, set())

    def test_picker_menu_keyboard_and_aria(self):
        for part in ('role", "menu"', "m.tabIndex = -1", 'aria-expanded', 'menuitemradio', 'aria-checked',
                     '"ArrowDown"', '"ArrowUp"', '"Home"', '"End"', '"Escape"', '"Tab"', 'closeMenu(); button.focus()'):
            self.assertIn(part, self.js)
        self.assertIn('data-brick="${br.k}"', self.js)
        self.assertIn('aria-haspopup="menu"', self.js)
        self.assertIn('placeholder="Filter"', self.js)
        self.assertIn('class="pick', self.js)
        self.assertNotIn("✓", self.css)

    def test_css_discipline(self):
        for pattern in (r"border-left\s*:\s*[3-9]px\s+solid", r"font-weight\s*:\s*(?:800|900)\b",
                        r"transition\s*:[^;]*\ball\b", r"text-transform\s*:\s*uppercase",
                        r"(?:linear|radial|conic)-gradient\s*\(", r"background(?:-color)?\s*:\s*#000(?:000)?\b"):
            self.assertNotRegex(self.css, pattern)
        outside = re.sub(r"(?ms)^:root[^{]*\{.*?^\}", "", self.css)
        self.assertNotRegex(outside, r"#[0-9a-fA-F]{3,8}\b|rgba?\(")
        sizes = [float(x) for x in re.findall(r"font(?:-size)?\s*:\s*[^;{}]*?(\d+(?:\.\d+)?)px", self.css)]
        self.assertTrue(sizes)
        self.assertGreaterEqual(min(sizes), 12.0)

    def test_touch_targets_mobile_nav_and_motion(self):
        coarse = self.css[self.css.index("@media (pointer:coarse)"):self.css.index("/* phone")]
        self.assertGreaterEqual(coarse.count("min-height:44px"), 6)
        self.assertIn("font-size:16px", coarse)
        self.assertIn(".draft textarea{min-height:88px;font-size:16px}", coarse)
        self.assertIn("grid-template-columns:repeat(6,minmax(0,1fr))", self.css)
        self.assertIn("prefers-reduced-motion:reduce", self.css)
        self.assertIn("prefers-reduced-transparency:reduce", self.css)
        self.assertNotIn("transition:all", self.css.replace(" ", ""))

    def test_states_and_copy(self):
        for text in ("No tasks yet", "Nothing to review", "Retry", "No runs yet", "Offline", "Nothing needs you",
                     "Back to review", "Undo", "Clear all filters", "No results"):
            self.assertIn(text, self.js)
        self.assertIn('popover="manual"', self.html)
        self.assertIn('aria-live="polite"', self.html)
        self.assertIn("class=\"skeleton\"", self.html)
        self.assertIn("role=\"alert\"", self.js)
        self.assertIn("dialog", self.css)
        self.assertIn("aria-labelledby=\"dlg-title\"", self.html)
        self.assertIn("No runs planned in the next 24 hours", self.js)
        self.assertIn('.bubble .txt.folded', self.js)
        self.assertNotIn(".txt.replie", self.js)
        self.assertIn("button.dataset.view", self.js)


if __name__ == "__main__":
    unittest.main()
