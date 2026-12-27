"""Offline Posts integration tests. Run with python3 -m unittest helper.test_posts_ui.

Requires ffmpeg, Playwright and Chrome. Use POSTS_TEST_BROWSER=webkit for WebKit.
The real HTTP bridge uses ephemeral loopback storage and a mocked editor. The page
cannot access the public network or the user's installed helper.
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

if __package__:
    from . import bridge
else:
    import bridge

PROJECT = Path(__file__).resolve().parent.parent
SITE = PROJECT / "src"
PAGES = bridge.PAGES + "/shredbound-dashboard/"
LOCAL = "http://127.0.0.1:47328"
IG = "instagram:shredbound.game"
YT = "youtube:shredbound"
TT = "tiktok:shredbound.official"
PLANS = [
    {"id": "first", "title": "First line", "caption": "Over the rail", "target": IG,
     "source": "Dghaf4ix9HK", "beats": [["0–3", "Would you try it?", "Film the grab."]]},
    {"id": "second", "title": "Second line", "caption": "Another run", "target": YT,
     "beats": [["0–2", "Where did I land?", "Show both skis."]]},
]


class PostsUITest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.playwright = sync_playwright().start()
        cls.addClassCleanup(cls.playwright.stop)
        cls.webkit = os.environ.get("POSTS_TEST_BROWSER") == "webkit"
        if not cls.webkit:
            cls.browser = cls.playwright.chromium.launch(
                channel="chrome", headless=True, chromium_sandbox=True)
            cls.addClassCleanup(cls.browser.close)
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.video = Path(tmp.name) / "portrait.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "color=c=blue:s=90x160:r=12:d=1", "-pix_fmt", "yuv420p",
                        "-c:v", "libx264", "-movflags", "+faststart", str(cls.video)], check=True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.server = bridge.Bridge(self.root, 0)
        self.addCleanup(self.server.server_close)
        self.site = self.root / "site"
        self.site.mkdir()
        (self.root / "plans.json").write_text(json.dumps(PLANS))
        shutil.copy(PROJECT / "helper/index.html", self.site)
        for name in ("style.css", "favicon.svg"):
            shutil.copy(SITE / name, self.site)
        # The test copy uses an ephemeral port. Never replace a running helper.
        module = (SITE / "posts.js").read_text()
        self.assertIn(LOCAL, module)
        (self.site / "posts.js").write_text(module.replace(LOCAL, self.server.local))
        self.received = []
        self.close_editor = threading.Event()
        mock = patch.object(bridge, "prepare", self.fake_editor)
        mock.start()
        self.addCleanup(mock.stop)
        thread = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.close_editor.set)
        if self.webkit:
            # An ephemeral WebKit context cannot save Files to IndexedDB.
            self.context = self.playwright.webkit.launch_persistent_context(
                self.root / "webkit", headless=True, service_workers="block")
        else:
            self.context = self.browser.new_context(service_workers="block")
        self.addCleanup(self.context.close)
        self.outbound = []
        self.context.route("**/*", self.route)
        self.page = self.context.new_page()
        self.errors = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.page.set_default_timeout(6000)
        self.find = self.page.locator

    def tearDown(self):
        self.assertEqual(self.outbound, [], "Unexpected external requests were blocked")
        self.assertEqual(self.errors, [])

    def fake_editor(self, target, video, caption, profile, report):
        self.received.append((target, video.read_bytes(), caption, profile))
        if target == YT:
            report("manual", "Testar manuell granskning.")
        else:
            report("review", "Redo för din granskning.")
        self.close_editor.wait(timeout=30)

    def route(self, route):
        req = route.request
        if req.url.startswith((self.server.local + "/", "blob:")):
            return route.continue_()
        if req.url.startswith(PAGES) and req.method == "GET":
            name = urlsplit(req.url[len(PAGES):]).path or "index.html"
            file = (self.site if name == "posts.js" else SITE) / name
            if file.parent == SITE or file.parent == self.site:
                if file.suffix in (".js", ".html", ".css", ".svg") and file.is_file():
                    return route.fulfill(path=file)
        if req.url == bridge.PAGES + "/api/records" and req.method == "GET":
            return route.fulfill(json={"records": []})
        if req.url.startswith("https://fonts.googleapis.com/"):
            return route.fulfill(content_type="text/css", body="")
        # Existing dashboard reads a sales count at startup. Keep it offline.
        if req.url.endswith("/functions/v1/stripe-stats"):
            return route.abort()
        self.outbound.append(req.url)
        return route.abort()

    def attach(self, file):
        self.find("[data-video]").set_input_files(file)
        self.check_preview(file)

    def check_preview(self, file):
        expect(self.find("[data-info]")).to_contain_text(file.name + " · 90 × 160")
        expect(self.find("sb-posts video")).to_be_visible()
        expect(self.find("[data-act=post]")).to_be_enabled()

    def test_embedded_farm_keeps_posts_draft(self):
        url = "https://shredbound-dashboard.gabriel-erikss137086.chatgpt.site/farm/?company=shredbound"
        def farm(route):
            self.assertNotIn("referer", route.request.headers)
            route.fulfill(content_type="text/html", body="<textarea></textarea>")
        self.page.route(url, farm)
        self.page.goto(self.server.local)
        expect(self.find(".post-beat b")).to_have_text("Would you try it?")
        self.find("sb-posts").evaluate("(el) => el.dataset.marker='unchanged'")
        self.find("nav [href='#farm']").click()
        frame = self.page.frame_locator(".farm-frame")
        expect(frame.locator("textarea")).to_be_visible()
        expect(self.find("sb-posts")).to_be_hidden()
        self.find("nav [href='#posts']").click()
        expect(self.find("iframe.farm-frame")).to_have_count(0)
        expect(self.find("sb-posts[data-marker=unchanged]")).to_be_visible()

    def test_multiple_entries_and_persistence(self):
        self.page.goto(self.server.local)
        expect(self.find(".post-beat b")).to_have_text("Would you try it?")
        expect(self.find("[data-act=post]")).to_be_disabled()
        self.find("[data-shot]").check()
        self.find("[data-field=copy]").fill("First draft 🔥")
        self.attach(self.video)
        self.find("[data-pick='1']").click()
        expect(self.find(".post-beat b")).to_have_text("Where did I land?")
        expect(self.find("[data-shot]")).not_to_be_checked()
        expect(self.find("[data-act=post]")).to_be_disabled()
        self.find("[data-field=target]").select_option(TT)
        self.find("[data-field=copy]").fill("Second draft")
        second = self.root / "other.mp4"
        shutil.copy(self.video, second)
        self.attach(second)
        self.page.once("dialog", lambda prompt: prompt.accept("POV challenge"))
        self.find("[data-act=new]").click()
        expect(self.find(".post-item")).to_have_count(3)
        expect(self.find("[data-field=target]")).to_have_value(TT)
        expect(self.find("[data-act=post]")).to_be_disabled()
        self.page.reload()
        expect(self.find(".post-script h3")).to_have_text("POV challenge")
        self.find("[data-pick='1']").click()
        self.check_preview(second)
        expect(self.find("[data-field=target]")).to_have_value(TT)
        expect(self.find("[data-field=copy]")).to_have_value("Second draft")
        self.find("[data-pick='0']").click()
        self.check_preview(self.video)
        expect(self.find("[data-field=target]")).to_have_value(IG)
        expect(self.find("[data-field=copy]")).to_have_value("First draft 🔥")
        expect(self.find("[data-shot]")).to_be_checked()
        expect(self.find(".post-beat b")).to_have_text("Would you try it?")
        self.assertFalse(self.received)

    def test_dashboard_review_and_explicit_confirmation(self):
        if not self.webkit:
            # Simulate clicking Allow on Chrome's local-network permission prompt.
            # Scoped to the temporary, isolated test browser context.
            self.context.grant_permissions(["local-network-access"], origin=bridge.PAGES)
        self.page.goto(PAGES + "#posts")
        expect(self.find("nav a[href='#posts']")).to_have_attribute("aria-current", "page")
        self.find("[data-list]").wait_for()
        if self.webkit and self.find(".post-notice a").count():
            # WebKit may block HTTPS → HTTP loopback as mixed content. Follow
            # the real fallback link while preserving the network block.
            # This WebKit build also reports the blocked request as a page error.
            denial = f"/{self.server.host}/plans due to access control checks."
            if denial in self.errors:
                self.errors.remove(denial)
            with self.context.expect_page() as opened:
                self.find(".post-notice a").click()
            self.page = opened.value
            self.page.on("pageerror", lambda error: self.errors.append(str(error)))
            self.find = self.page.locator
            expect(self.page).to_have_url(self.server.local + "/")
        expect(self.find(".post-beat b")).to_have_text("Would you try it?")
        caption = "Drop in! 🔥\n#shredbound"
        self.find("[data-field=copy]").fill(caption)
        self.attach(self.video)
        if self.page.url.startswith(PAGES):
            self.find("nav a[href='#feedback']").click()
            expect(self.find("sb-posts")).to_have_count(0)
            self.find("nav a[href='#posts']").click()
        else:
            self.page.reload()
        self.check_preview(self.video)
        self.find("[data-act=post]").click()
        expect(self.find("[data-status]")).to_have_text("Redo för din granskning.")
        expect(self.find("sb-posts [data-state]")).to_have_text("Förberedd")
        expect(self.find("[data-act=post]")).to_be_disabled()
        expect(self.find("[data-field=target]")).to_be_disabled()
        expect(self.find("[data-count]")).to_have_text("0 / 2 ute")
        self.assertEqual(self.received, [(IG, self.video.read_bytes(), caption, self.root / "profiles")])
        self.page.reload()
        expect(self.find("sb-posts [data-state]")).to_have_text("Förberedd")
        self.close_editor.set()
        expect(self.find("[data-act=post]")).to_be_enabled()
        expect(self.find("[data-count]")).to_have_text("0 / 2 ute")
        self.page.once("dialog", lambda prompt: prompt.accept())
        self.find("[data-act=mark]").click()
        expect(self.find("[data-count]")).to_have_text("1 / 2 ute")
        expect(self.find("[data-act=post]")).to_be_disabled()
        self.find("[data-act=mark]").click()
        expect(self.find("[data-count]")).to_have_text("0 / 2 ute")
        self.assertEqual(len(self.received), 1)

    def test_youtube_manual_handoff(self):
        self.page.goto(self.server.local)
        self.find("[data-pick='1']").click()
        self.attach(self.video)
        self.find("[data-field=title]").fill("")
        self.find("[data-act=post]").click()
        expect(self.find("[data-status]")).to_contain_text("YouTube")
        self.assertFalse(self.received)
        self.find("[data-field=title]").fill("How did he land?")
        self.find("[data-act=post]").click()
        expect(self.find("[data-status]")).to_have_text("Testar manuell granskning.")
        expect(self.find("[data-download]")).to_be_visible()
        expect(self.find("[data-field=copy]")).to_be_disabled()
        expect(self.find("[data-count]")).to_have_text("0 / 2 ute")
        self.assertEqual(self.received, [(YT, self.video.read_bytes(), "How did he land?\nAnother run",
                                          self.root / "profiles")])
        self.close_editor.set()
        expect(self.find("[data-act=post]")).to_be_enabled()
        expect(self.find("sb-posts [data-state]")).to_have_text("Video klar")


if __name__ == "__main__":
    unittest.main()
