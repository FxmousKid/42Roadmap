"""The real pages in web/: the footer on every page, nothing the Content-Security-Policy would block, and no
broken local links."""
import os
import unittest
from html.parser import HTMLParser

from server import app, config

WEB = os.path.join(config.ROOT, "web")
PAGES = ("index.html", "privacy.html", "admin.html")
FOOTER_LINE = "42Roadmap · for 42 students · unofficial, not affiliated with 42"
ROUTES = {"/", "/privacy", "/admin", "/api/export", "/auth/dev"}     # local links that aren't files in web/


class Audit(HTMLParser):
    def __init__(self):
        super().__init__()
        self.blocked, self.links, self.footer = [], [], ""
        self._script = self._in_footer = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "style" or "style" in attrs or any(name.startswith("on") for name in attrs):
            self.blocked.append(f"<{tag}> inline style or handler")
        if tag == "script":
            self._script = True
            if not attrs.get("src"):
                self.blocked.append("inline <script>")
        if tag == "footer" and "foot" in (attrs.get("class") or "").split():
            self._in_footer = True
        for name in ("href", "src"):
            if (attrs.get(name) or "").startswith("/"):
                self.links.append(attrs[name])

    def handle_endtag(self, tag):
        if tag == "script":
            self._script = False
        if tag == "footer":
            self._in_footer = False

    def handle_data(self, data):
        if self._script and data.strip():
            self.blocked.append("inline <script> content")
        if self._in_footer:
            self.footer += data


def audit(name):
    parser = Audit()
    with open(os.path.join(WEB, name), encoding="utf-8") as f:
        parser.feed(f.read())
    return parser


class PagesTest(unittest.TestCase):
    def test_footer_on_every_page(self):
        for name in PAGES:
            page = audit(name)
            self.assertIn(FOOTER_LINE, " ".join(page.footer.split()), name)
            self.assertIn("/privacy", page.links, name)
        for name in PAGES:
            with open(os.path.join(WEB, name), encoding="utf-8") as f:
                self.assertIn(config.REPO_URL + '"', f.read(), name)
        self.assertIn(FOOTER_LINE, app.FOOTER, "the server's own pages (login results)")
        self.assertIn('class="foot"', app.FOOTER)

    def test_nothing_the_csp_blocks(self):
        for name in PAGES:
            self.assertEqual(audit(name).blocked, [], name)

    def test_local_links_exist(self):
        for name in PAGES:
            for link in audit(name).links:
                path = link.split("?")[0]
                if path not in ROUTES:
                    self.assertTrue(os.path.isfile(os.path.join(WEB, path.lstrip("/"))), f"{name}: {link}")

    def test_privacy_page_shows_the_configured_contact(self):
        with open(os.path.join(WEB, "privacy.html"), encoding="utf-8") as f:
            self.assertIn(app.CONTACT_PLACEHOLDER.decode(), f.read())


if __name__ == "__main__":
    unittest.main()
