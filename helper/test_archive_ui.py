"""Offline raw-take archive tests. No request leaves the browser."""

import unittest
from urllib.parse import unquote, urlsplit

from playwright.sync_api import expect, sync_playwright

if __package__:
    from . import test_posts_ui as fixtures
else:
    import test_posts_ui as fixtures


class ArchiveUITest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        cls.browser = pw.chromium.launch(channel="chrome", headless=True, chromium_sandbox=True)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.context = self.browser.new_context(service_workers="block")
        self.addCleanup(self.context.close)
        self.context.route("**/*", self.route)
        self.page = self.context.new_page()
        self.find = self.page.locator
        self.requests = []
        self.pending = []
        self.errors = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))

    def tearDown(self):
        self.assertEqual(self.errors, [])
        self.assertEqual(self.pending, [])

    def route(self, route):
        req = route.request
        path = urlsplit(req.url).path
        if not req.url.startswith(fixtures.LOCAL + "/"):
            if not req.url.startswith("https://fonts.googleapis.com/"):
                self.errors.append("Unexpected network request")
            return route.abort()
        if path == "/":
            return route.fulfill(path=fixtures.PROJECT / "helper/index.html")
        if path in ("/posts.js", "/style.css", "/favicon.svg"):
            return route.fulfill(path=fixtures.SITE / path[1:])
        if path == "/plans":
            return route.fulfill(json=fixtures.PLANS)
        if path == "/archive":
            return route.fulfill(json={"plans": {
                key: {"count": i, "url": "https://drive.google.com/drive/folders/" + key}
                for i, key in enumerate(("first", "second"))}})
        if path in ("/archive/first", "/archive/second") and req.method == "POST":
            self.requests.append((path, unquote(req.headers["x-file-name"])))
            self.pending.append(route)
            return
        self.errors.append(path)
        route.abort()

    def reply(self, **result):
        self.pending.pop(0).fulfill(status=503 if "error" in result else 200, json=result)

    def test_queue_switch_retry_and_no_social_upload(self):
        self.page.goto(fixtures.LOCAL + "/?plan=second")
        expect(self.find(".post-script h3")).to_have_text("Second line")
        expect(self.find("[data-pairs]")).to_contain_text("1 verifierat filpar")
        self.find("[data-takes]").set_input_files([
            {"name": "Åk 1.MOV", "mimeType": "video/quicktime", "buffer": b"movie"},
            {"name": "take.wav", "mimeType": "audio/wav", "buffer": b"voice"}])
        expect(self.find(".post-take").last).to_contain_text("I kö")
        self.find("[data-pick='0']").click()
        expect(self.find("[data-pairs]")).to_contain_text("0 verifierade")
        self.assertEqual(self.requests, [("/archive/second", "Åk 1.MOV")])
        self.reply(name="Åk 1.MOV", count=2)
        self.find("[data-pick='1']").click()
        expect(self.find(".post-take").first).to_contain_text("Två kopior verifierade")
        self.assertEqual(self.requests[-1], ("/archive/second", "take.wav"))
        self.reply(error="Uppladdningen avbröts")
        expect(self.find(".take-error")).to_have_text("Uppladdningen avbröts")
        with self.page.expect_request("**/archive/second"):
            self.find("[data-act=retry-take]").click()
        self.reply(name="take.wav", count=3)
        expect(self.find("[data-pairs]")).to_contain_text("3 verifierade")
        expect(self.find("[data-take-progress]")).to_contain_text("2 av 2 filer klara")
        expect(self.find("[data-act=post]")).to_be_disabled()
        self.assertEqual(self.requests[1:], [("/archive/second", "take.wav")] * 2)
        self.assertNotIn("take.wav", self.page.evaluate("JSON.stringify(localStorage)"))

    def test_drag_drop_validates_each_file(self):
        self.page.goto(fixtures.LOCAL + "/")
        self.find("[data-act=originals]").wait_for()
        with self.page.expect_request("**/archive/first"):
            self.find("[data-originals]").evaluate("""box => {
                const dataTransfer = new DataTransfer();
                for(const name of ['skip.txt', 'take.m4a'])
                  dataTransfer.items.add(new File(['fixture'], name));
                box.dispatchEvent(new DragEvent('drop', {dataTransfer, bubbles:true}));
            }""")
        self.reply(name="take.m4a", count=1)
        expect(self.find(".take-error")).to_contain_text("ljud- eller videofil")
        expect(self.find("[data-pairs]")).to_contain_text("1 verifierat filpar")
        self.assertEqual(self.requests, [("/archive/first", "take.m4a")])
