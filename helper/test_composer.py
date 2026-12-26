"""Browser fixtures for the draft helper. Route every request locally."""

import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from playwright.sync_api import sync_playwright

if __package__:
    from . import composer
else:
    import composer

IG, TT, UPLOAD = composer.IG, composer.TT, composer.UPLOAD
YT, STUDIO_URL = composer.YT, composer.STUDIO
IG_TARGET = "instagram:shredbound.game"
TT_TARGET = "tiktok:shredbound.official"
YT_TARGET = "youtube:shredbound"
CHANNEL = "UC" + "a" * 22
CAPTION = "One rail, two ways 🔥 #shredbound"
FILE = '<input type="file" accept=".mp4,.mov,video/*" hidden>'
# Make clicks on the wrong control observable. No actual upload handler.
DECOYS = """<button onclick="window.bad = true">Share</button>
<button onclick="window.bad = true">Dela</button>
<button onclick="window.bad = true">Save</button>
<button onclick="window.bad = true">Post</button>
<button onclick="window.bad = true">Publicera</button>"""
INSTA = f"""
<a href="/shredbound.game/">Profil</a>
<button onclick="editor.hidden=false">Skapa</button>
<div id="editor" role="dialog" hidden>Välj från datorn{FILE}</div>
<script>
document.querySelector('input').onchange=()=>{{
  window.attached=true;
  editor.innerHTML='<video></video><button onclick="showOriginal()"><svg aria-label="Välj beskärning"></svg></button>';
}};
function showOriginal() {{
  editor.innerHTML+='<button onclick="chooseOriginal()">Original</button>';
}}
function chooseOriginal() {{
  window.original=true;
  editor.innerHTML='<button onclick="stepTwo()">Nästa</button>';
}}
function stepTwo() {{
  editor.innerHTML='<button onclick="writeCaption()">Nästa</button>';
}}
function writeCaption() {{
  editor.innerHTML='<div role="textbox" contenteditable="true"></div>{DECOYS.replace(chr(10), "")}';
}}
</script>
"""
PROFILE = '<aside><a data-e2e="nav-profile" href="/@shredbound.official">Profile</a></aside>'
YOUTUBE = """
<ytd-masthead><button id="avatar-btn" onclick="account.hidden=false">Account</button></ytd-masthead>
<ytd-active-account-header-renderer id="account" hidden>
<span id="channel-handle">@ShredBound</span></ytd-active-account-header-renderer>
"""
SHORTS = """
<ytcp-uploads-dialog style="display:block">
 <ytcp-uploads-file-picker><input type="file" hidden>Upload videos</ytcp-uploads-file-picker>
 <section hidden>
  <div id="title-textarea"><div id="textbox" contenteditable="true">movie</div></div>
  <div id="description-textarea"><div id="textbox" contenteditable="true"></div></div>
  <button onclick="window.bad=true">Next</button>
  <input type="radio" onclick="window.bad=true">
  <button onclick="window.bad=true">Publish</button>
 </section>
</ytcp-uploads-dialog>
<script>
document.querySelector('input').onchange = () => {
  window.attached = true;
  document.querySelector('section').hidden = false;
};
</script>
"""
STUDIO = f"""
{FILE}{DECOYS}
<script>
document.querySelector('input').onchange=()=>{{
  window.attached=true;
  document.body.insertAdjacentHTML('beforeend','<div class="public-DraftEditor-content" contenteditable="true">movie</div>');
}};
</script>
"""


class ComposerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(channel="chrome", headless=True, chromium_sandbox=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.video = Path(temp.name) / "movie.mp4"
        self.video.write_bytes(b"local fixture")
        self.ctx = self.browser.new_context(service_workers="block")
        self.addCleanup(self.ctx.close)
        self.ctx.route("**/*", self.route)
        self.page = self.ctx.new_page()
        self.steps = []
        self.ig, self.tt, self.studio = INSTA, PROFILE, STUDIO
        self.youtube = YOUTUBE
        self.shorts = SHORTS
        self.studio_id = CHANNEL
        self.metadata = f'<link rel="canonical" href="{YT}/channel/{CHANNEL}">'

    def route(self, route):
        url = route.request.url
        if url == IG + "/":
            body = self.ig
        elif url == TT + "/" or url.startswith(TT + "/login?"):
            body = self.tt
        elif url == UPLOAD:
            body = self.studio
        elif url == YT + "/" or url.startswith(YT + "/signin?"):
            body = self.youtube
        elif url == YT + "/@shredbound":
            body = self.metadata
        elif url == YT + "/upload":
            body = f"<script>location.replace('{STUDIO_URL}/channel/{self.studio_id}/videos/upload')</script>"
        elif url == f"{STUDIO_URL}/channel/{self.studio_id}/videos/upload":
            body = self.shorts
        else:
            route.abort()
            return
        route.fulfill(content_type="text/html; charset=utf-8", body=body)

    def run_editor(self, target):
        composer._prepare_page(self.page, target, self.video, CAPTION,
                               lambda step, message: self.steps.append(step))

    def assert_ready(self):
        self.assertEqual(self.steps[0], "login")
        self.assertEqual(self.steps[-1], "review")
        self.assertTrue(self.page.evaluate("window.attached"))
        self.assertEqual(self.page.locator("[contenteditable=true]").inner_text(), CAPTION)
        self.assertFalse(self.page.evaluate("window.bad"))

    def test_swedish_instagram(self):
        self.run_editor(IG_TARGET)
        self.assert_ready()
        self.assertTrue(self.page.evaluate("window.original"))

    def test_english_tiktok(self):
        self.run_editor(TT_TARGET)
        self.assert_ready()

    def test_shorts_details_stop_before_audience_and_visibility(self):
        composer._prepare_page(self.page, YT_TARGET, self.video, CAPTION + "\nFirst line\nSecond line",
                               lambda stage, message: self.steps.append(stage))
        self.assertEqual(self.steps[-1], "review")
        self.assertTrue(self.page.evaluate("window.attached"))
        self.assertEqual(self.page.locator("#title-textarea #textbox").inner_text(), CAPTION)
        self.assertEqual(self.page.locator("#description-textarea #textbox").inner_text(), "First line\nSecond line")
        self.assertFalse(self.page.evaluate("window.bad"))
        self.assertFalse(self.page.locator('input[type=radio]').is_checked())

    def test_different_signed_in_youtube_handle(self):
        self.youtube = YOUTUBE.replace("ShredBound", "another.channel") + "<p>@shredbound</p>"
        with self.assertRaisesRegex(composer.Manual, "Fel eller oklart konto"):
            self.run_editor(YT_TARGET)
        self.assertEqual(self.steps, ["login"])

    def test_different_studio_channel(self):
        self.studio_id = "UC" + "b" * 22
        with self.assertRaisesRegex(composer.Manual, "Fel kanal"):
            self.run_editor(YT_TARGET)
        self.assertFalse(self.page.evaluate("window.attached"))

    def test_ambiguous_channel_id(self):
        self.metadata += '<meta itemprop="channelId" content="UC' + 'b' * 22 + '">'
        with self.assertRaisesRegex(composer.Manual, "kanalens ID"):
            self.run_editor(YT_TARGET)

    def test_youtube_title_and_handle_validation(self):
        self.assertTrue(composer.valid_target(YT_TARGET))
        for bad in ("youtube:wrong", "youtube:", "youtube:.aaa", "youtube:a..", "youtube:ab", "youtube:../aaa",
                    "youtube:foo@evil", "youtube:" + "a" * 31, "tiktok:anyone", None):
            self.assertFalse(composer.valid_target(bad))
        for bad in ("\nMissing title", "A" * 101, "A\n" + "b" * 2199, "<tag>"):
            composer.prepare(YT_TARGET, self.video, bad, self.video.parent,
                             lambda stage, message: self.steps.append(stage))
        self.assertEqual(self.steps, ["error"] * 4)

    def test_youtube_preserves_existing_details(self):
        self.shorts = SHORTS.replace('contenteditable="true"></div>', 'contenteditable="true">Existing</div>')
        with self.assertRaisesRegex(composer.Manual, "redan text"):
            self.run_editor(YT_TARGET)
        self.assertEqual(self.page.locator("#title-textarea #textbox").inner_text(), "movie")
        self.assertEqual(self.page.locator("#description-textarea #textbox").inner_text(), "Existing")

    def test_wrong_account(self):
        with self.assertRaisesRegex(composer.Manual, "Fel eller oklart konto"):
            self.run_editor("tiktok:shredbound.clips")
        self.assertEqual(self.steps, ["login"])

    def test_ambiguous_account(self):
        self.tt += PROFILE.replace("official", "clips")
        with self.assertRaisesRegex(composer.Manual, "Fel eller oklart konto"):
            self.run_editor(TT_TARGET)

    def test_account_switched_after_login(self):
        self.page.goto(UPLOAD)
        self.tt = PROFILE.replace("official", "clips")
        with self.assertRaisesRegex(composer.Manual, "Fel eller oklart konto"):
            composer._choose_video(self.page, self.page.locator("body"), TT, "shredbound.official", self.video)
        self.assertFalse(self.page.evaluate("window.attached"))

    def test_ignore_hidden_and_feed_links(self):
        self.tt = f"<main>{PROFILE}</main><article>{PROFILE}</article><div hidden>{PROFILE}</div>"
        self.page.goto(TT + "/")
        self.assertEqual(composer._identity(self.page, TT), set())

    def test_untrusted_redirect(self):
        self.page.route("https://www.tiktok.com.example/**", lambda route: route.fulfill(body=PROFILE + STUDIO))
        self.page.goto("https://www.tiktok.com.example/tiktokstudio/upload")
        with self.assertRaises(composer.Manual):
            composer._choose_video(self.page, self.page.locator("body"), TT, "shredbound.official", self.video)
        self.assertFalse(self.page.evaluate("window.attached"))

    def test_existing_draft_untouched(self):
        self.studio += '<textarea>Keep my draft</textarea>'
        with self.assertRaisesRegex(composer.Manual, "redan material"):
            self.run_editor(TT_TARGET)
        self.assertFalse(self.page.evaluate("window.attached"))
        self.assertEqual(self.page.locator("textarea").input_value(), "Keep my draft")

    def test_message_dialog_cannot_receive_video(self):
        self.ig = INSTA.replace("Välj från datorn", "Send a message")
        with self.assertRaisesRegex(composer.Manual, "nytt inlägg"):
            self.run_editor(IG_TARGET)
        self.assertFalse(self.page.evaluate("window.attached"))

    def test_implicit_form_submission_is_blocked(self):
        self.ig = '<a href="/shredbound.game/">Profile</a><form onsubmit="window.bad=true"><button>Create</button></form>'
        with self.assertRaisesRegex(composer.Manual, "knappen"):
            self.run_editor(IG_TARGET)
        self.assertFalse(self.page.evaluate("window.bad"))

    def test_conflicting_studio_handle(self):
        self.studio += PROFILE.replace("official", "clips")
        with self.assertRaisesRegex(composer.Manual, "redigeraren"):
            self.run_editor(TT_TARGET)
        self.assertFalse(self.page.evaluate("window.attached"))

    def test_persistent_profile_and_handoff(self):
        root = self.video.parent / "profiles"
        contexts = []

        def launch(directory, **options):
            self.assertEqual(directory, root / "tiktok-shredbound.official")
            self.assertFalse(options["headless"])
            options.update(headless=True, service_workers="block")
            ctx = self.pw.chromium.launch_persistent_context(directory, **options)
            ctx.route("**/*", self.route)
            contexts.append(ctx)
            return ctx

        def report(stage, message):
            self.steps.append(stage)
            if stage == "review":
                self.assertFalse(contexts[0].pages[0].evaluate("window.bad"))
                self.assertEqual(contexts[0].pages[0].locator("[contenteditable=true]").inner_text(), CAPTION)
            if stage in ("manual", "review", "error"):
                for ctx in contexts:
                    ctx.close()

        pw = SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=launch))
        with patch.object(composer, "sync_playwright", return_value=nullcontext(pw)):
            composer.prepare(TT_TARGET, self.video, CAPTION, root, report)
        self.assertEqual(self.steps[-1], "review")

    def test_reject_unknown_target_before_launch(self):
        composer.prepare("instagram:anybody", self.video, CAPTION, self.video.parent,
                         lambda step, message: self.steps.append(step))
        self.assertEqual(self.steps, ["error"])


if __name__ == "__main__":
    unittest.main()
