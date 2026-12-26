"""The bridge tests use loopback, disposable storage and a fake Chrome editor."""

import json
import tempfile
import threading
import time
import unittest
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

if __package__:
    from . import bridge
else:
    import bridge

VIDEO = b"\0\0\0\x18ftypisom" + b"0" * (1024**2 + 1)
CAPTION = "Same rail 🔥\nJa? 100% #åkning"
TARGET = "instagram:shredbound.game"
API = {"Origin": bridge.PAGES, "X-Shredbound-Posts": "1"}
POST = {**API, "X-Caption": quote(CAPTION), "X-Target": TARGET, "Content-Type": "video/mp4"}


class BridgeTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.staging = self.root / "staging"
        self.staging.mkdir()
        self.stale = self.staging / ("draft-" + "1" * 32 + ".mov")
        self.stale.touch()
        self.keep = self.staging / "family.mov"
        self.keep.touch()
        self.server = bridge.Bridge(self.root, 0)
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(self.server.shutdown)
        mock = patch.object(bridge, "prepare")
        self.editor = mock.start()
        self.addCleanup(mock.stop)

    def request(self, path="/plans", headers=API, *, method="GET", body=None):
        con = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            con.request(method, path, body, headers)
            res = con.getresponse()
            data = res.read()
            if data and res.headers.get_content_type() == "application/json":
                data = json.loads(data)
            return res.status, data, res.headers
        finally:
            con.close()

    def post(self, body=VIDEO, **headers):
        return self.request("/prepare", {**POST, **headers}, method="POST", body=body)[:2]

    def poll(self, key, stage):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            code, value, _ = self.request("/status/" + key)
            self.assertEqual(code, 200)
            if value["stage"] == stage and (stage != "error" or not value["active"]):
                return value
            time.sleep(0.01)
        self.fail(f"No {stage} state")

    def test_scope_local_assets_and_plan_loading(self):
        self.assertFalse(self.stale.exists())
        self.assertTrue(self.keep.exists())
        self.assertEqual(self.request()[:2], (200, []))
        plans = self.root / "plans.json"
        plans.write_text('[{"title": "Private"}]')
        local = {"Sec-Fetch-Site": "same-origin", "X-Shredbound-Posts": "1"}
        self.assertEqual(self.request(headers=local)[:2], (200, [{"title": "Private"}]))
        self.assertEqual(self.request(headers=API)[2]["Access-Control-Allow-Origin"], bridge.PAGES)
        plans.write_text("not JSON")
        self.assertEqual(self.request()[0], 500)
        plans.write_text("{}")
        self.assertEqual(self.request()[0], 500)
        (self.root / "site").mkdir()
        (self.root / "site/index.html").write_text("Posts")
        code, data, headers = self.request("/", {})
        self.assertEqual((code, data), (200, b"Posts"))
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        for path in ("/../plans.json", "/profiles", "/staging/family.mov", "/status"):
            self.assertEqual(self.request(path)[0], 404)

    def test_cross_origin_access(self):
        preflight = {"Origin": bridge.PAGES,
                     "Access-Control-Request-Method": "POST",
                     "Access-Control-Request-Headers": ", ".join(POST.keys() - {"Origin"}),
                     "Access-Control-Request-Private-Network": "true"}
        code, _, headers = self.request("/prepare", preflight, method="OPTIONS")
        self.assertEqual(code, 204)
        self.assertEqual(headers["Access-Control-Allow-Origin"], bridge.PAGES)
        self.assertEqual(headers["Access-Control-Allow-Private-Network"], "true")
        self.assertNotIn("Access-Control-Allow-Credentials", headers)
        for override in ({"Origin": "https://evil.invalid"}, {"Host": "evil.invalid"},
                         {"Access-Control-Request-Headers": "Authorization"}):
            code, _, headers = self.request("/prepare", {**preflight, **override}, method="OPTIONS")
            self.assertEqual(code, 403)
            self.assertNotIn("Access-Control-Allow-Private-Network", headers)
        for headers in ({}, {"Origin": bridge.PAGES}, {"X-Shredbound-Posts": "1"},
                        {**API, "Host": "localhost"}, {**API, "Origin": "null"},
                        {**API, "Authorization": "bad"}, {**API, "Cookie": "bad"}):
            self.assertEqual(self.request(headers=headers)[0], 403)

    def test_validate_before_launching_editor(self):
        for name, value, code in (
            ("Origin", "https://xoxy123.github.io.example.org", 403), ("Host", "invalid", 403),
            ("X-Shredbound-Posts", "", 403), ("X-Target", "instagram:someone.else", 400),
            ("X-Caption", "a" * 2201, 400), ("X-Caption", "%00", 400),
            ("X-Caption", "%ff", 400), ("X-Caption", "what%zz", 400),
            ("Content-Length", str(bridge.MAX_VIDEO + 1), 413), ("Content-Type", "image/jpeg", 415),
        ):
            self.assertEqual(self.post(VIDEO[:12], **{name: value})[0], code)
        self.assertEqual(self.post(b"bad file formats")[0], 415)
        self.assertEqual(self.post(b"")[0], 413)
        self.editor.assert_not_called()
        self.assertFalse(self.server.busy)
        self.assertEqual(list(self.staging.iterdir()), [self.keep])

    def test_review_busy_cleanup_and_expiry(self):
        close = threading.Event()
        self.addCleanup(close.set)

        def fake(target, video, caption, profile, report):
            report("review", "Kontrollera videon.")
            close.wait(5)

        self.editor.side_effect = fake
        code, body = self.post()
        self.assertEqual(code, 202)
        key = body["id"]
        self.assertRegex(key, "^[a-f0-9]{32}$")
        state = self.poll(key, "review")
        self.assertTrue(state["active"])
        self.assertNotIn(CAPTION, str(state))
        target, file, caption, profile, _ = self.editor.call_args.args
        self.assertEqual((target, file.read_bytes(), caption, profile), (TARGET, VIDEO, CAPTION, self.root / "profiles"))
        self.assertEqual(self.post()[0], 409)
        self.assertEqual(self.editor.call_count, 1)
        close.set()
        self.assertFalse(self.poll(key, "closed")["active"])
        self.assertFalse(file.exists())
        self.assertFalse(self.server.busy)
        with patch.object(bridge.time, "monotonic", return_value=time.monotonic() + 901):
            self.assertIsNone(self.server.status(key))
        self.assertEqual(self.request("/status/" + key)[0], 404)

    def test_youtube_handle_and_title(self):
        channel = "youtube:shredbound"
        for target, title in (("youtube:shredbound.game", "Hi"), ("youtube:", "Hi"), ("youtube:../outside", "Hi"),
                              ("youtube:@shredbound", "Hi"), (channel, "\nMissing title"),
                              (channel, "ab<cd"), (channel, "a" * 101)):
            self.assertEqual(self.post(VIDEO[:12], **{"X-Target": target, "X-Caption": quote(title)})[0], 400)
        self.editor.assert_not_called()
        code, body = self.post(**{"X-Target": channel})
        self.assertEqual(code, 202)
        self.poll(body["id"], "closed")
        self.assertEqual(self.editor.call_args.args[0], channel)
        self.assertEqual(self.editor.call_args.args[2], CAPTION)

    def test_no_exception_or_caption_leak(self):
        self.editor.side_effect = RuntimeError(CAPTION)
        code, body = self.post(**{"Content-Type": "video/quicktime", "Origin": self.server.local})
        self.assertEqual(code, 202)
        state = self.poll(body["id"], "error")
        self.assertNotIn(CAPTION, state["message"])
        self.assertEqual(self.editor.call_args.args[1].suffix, ".mov")
        self.assertFalse(self.server.busy)
        self.assertEqual(list(self.staging.iterdir()), [self.keep])


if __name__ == "__main__":
    unittest.main()
