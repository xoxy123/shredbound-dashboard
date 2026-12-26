"""Loopback downloads with disposable manifests and fake video bytes only."""
import json
import unittest

if __package__:
    from . import test_bridge
else:
    import test_bridge


class LocalEditsTest(unittest.TestCase):
    def setUp(self):
        bridge = test_bridge.BridgeTest('test_cross_origin_access')
        self.addCleanup(bridge.doCleanups)
        bridge.setUp()
        self.request = bridge.request
        self.local = bridge.server.local
        self.root = bridge.root
        self.manifest = self.root / "plans.json"
        self.folder = self.root / "edits" / "line-2"
        self.folder.mkdir(parents=True)
        self.path = "/edits/line-2/es-fr.mp4"
        self.cover = "/edits/line-2/es-fr.cover.jpg"
        self.video = self.folder / "es-fr.mp4"
        self.video.write_bytes(test_bridge.VIDEO)
        (self.folder / "es-fr.cover.jpg").write_bytes(b"JPEG fixture")
        self.headers = {"Sec-Fetch-Site": "same-origin"}
        self.manifest.write_text(json.dumps([{"id": "line-2", "exports": {"es-fr": self.path}}]))

    def test_deep_link_only_accepts_complete_language_pair(self):
        (self.root / "site").mkdir()
        (self.root / "site/index.html").write_text("Posts")
        for path in ("/?plan=line-2", "/?plan=line-2&voice=es&text=fr"):
            self.assertEqual(self.request(path, {})[:2], (200, b"Posts"))
        for suffix in ("&voice=es", "&voice=ES&text=fr", "&voice=es&text=fra", "&other=x", "/../"):
            self.assertNotEqual(self.request("/?plan=line-2" + suffix, {})[0], 200)

    def test_private_attachment_and_local_fetch(self):
        for path, expected, kind, suffix in [
            (self.path, test_bridge.VIDEO, "video/mp4", ".mp4"),
            (self.cover, b"JPEG fixture", "image/jpeg", ".cover.jpg"),
        ]:
            for request_headers in (self.headers, {"Origin": self.local}, {**self.headers, "Origin": self.local}):
                code, body, headers = self.request(path, request_headers)
                self.assertEqual((code, body), (200, expected))
                self.assertEqual(headers.get_content_type(), kind)
                self.assertEqual(int(headers["Content-Length"]), len(expected))
                self.assertIn("no-store", headers["Cache-Control"])
                self.assertEqual(headers["Cross-Origin-Resource-Policy"], "same-origin")
                self.assertNotIn("Access-Control-Allow-Origin", headers)
                self.assertEqual(headers["Content-Disposition"], f'attachment; filename="line-2-es-fr{suffix}"')

    def test_external_hosts_and_conflicting_headers_are_rejected_without_cors(self):
        for path in (self.path, self.cover):
            for headers in ({}, test_bridge.API, {**self.headers, "Host": "invalid"},
                            {**self.headers, "Origin": "null"}, {"Sec-Fetch-Site": "none"},
                            {"Origin": self.local, "Sec-Fetch-Site": "cross-site"},
                            {"Origin": self.local, "Sec-Fetch-Site": "same-site"}):
                code, _, response = self.request(path, headers)
                self.assertEqual(code, 403)
                self.assertNotIn("Access-Control-Allow-Origin", response)
            code, _, response = self.request(path, {**test_bridge.API,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "x-shredbound-posts"}, method="OPTIONS")
            self.assertEqual(code, 403)
            self.assertNotIn("Access-Control-Allow-Origin", response)

    def test_unlisted_or_malformed_edits(self):
        for path in ("/edits/line-2/../line-2/es-fr.mp4", "/edits/%2e%2e/es-fr.mp4",
                     "/edits/line-2/es-fr.mp4?x", "/edits/line-2/es-fr.jpg",
                     "/edits/line-2/ES-fr.mp4", "/edits/line-2/es-fr.srt"):
            self.assertEqual(self.request(path, self.headers)[0], 404)
        for item in [{"id": "line-2", "exports": {"es-fr": self.cover}},
                     {"id": "other", "exports": {"es-fr": self.path}},
                     {"id": "line-2", "exports": {"en-fr": self.path}},
                     {"id": "line-2", "exports": []}, None]:
            self.manifest.write_text(json.dumps([item]))
            for path in (self.path, self.cover):
                self.assertEqual(self.request(path, self.headers)[0], 404)
        self.manifest.write_text("not JSON")
        self.assertEqual(self.request(self.path, self.headers)[0], 404)
        self.manifest.unlink()
        self.assertEqual(self.request(self.path, self.headers)[0], 404)

    def test_symlinks_cannot_replace_manifest_parent_directory_or_file(self):
        for entry in (self.manifest, self.folder.parent, self.folder, self.video):
            moved = entry.with_name("original-" + entry.name)
            entry.rename(moved)
            entry.symlink_to(moved)
            self.assertEqual(self.request(self.path, self.headers)[0], 404)
            entry.unlink()
            moved.rename(entry)
        self.video.unlink()
        self.assertEqual(self.request(self.path, self.headers)[0], 404)


if __name__ == "__main__":
    unittest.main()
