"""Offline multilingual coverage, including baseline flows against enriched plans."""
import json
import subprocess

from playwright.sync_api import expect

if __package__:
    from . import test_posts_ui as fixtures
else:
    import test_posts_ui as fixtures

MOVIE = "/edits/second/es-fr.mp4"


def localized(plan):
    out = dict(plan, locales={})
    for code, line in (("en", plan["beats"][0][1]), ("es", "¿Dónde caí?"), ("fr", "J’ai atterri où ?")):
        out["locales"][code] = dict(
            title=plan["title"] if code == "en" else f"Title {code}",
            hook=f"Hook {code} | ici", voice=[line], subs=[line],
            caption=plan["caption"] if code == "en" else f"{code} #ski",
            srt="1\n00:00:00,000 --> 00:00:02,000\n" + line + "\n")
    if plan["id"] == "second":
        out["exports"] = {"es-fr": MOVIE}
    return out


class LocalizedPostsUITest(fixtures.PostsUITest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cover = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(cls.video),
                                             "-frames:v", "1", "-f", "mjpeg", "-"])

    def setUp(self):
        super().setUp()
        self.plans = list(map(localized, fixtures.PLANS))
        self.write_plans(self.plans)
        self.movies = []
        movie = self.root / MOVIE.lstrip("/")
        movie.parent.mkdir(parents=True)
        movie.write_bytes(self.video.read_bytes())
        self.cover_path = movie.with_suffix(".cover.jpg")
        self.cover_path.write_bytes(self.cover)
        self.page.add_init_script("""Object.defineProperty(navigator,'clipboard',{value:{
            writeText: async value => {window.copied=value;}
        }});""")

    def write_plans(self, plans):
        (self.root / "plans.json").write_text(json.dumps(plans))

    def route(self, route):
        if route.request.url == self.server.local + MOVIE:
            self.movies.append(route.request.method)
        return super().route(route)

    def test_upgrade_and_independent_drafts(self):
        self.write_plans(fixtures.PLANS)
        self.page.goto(self.server.local + "/?plan=second")
        self.find("[data-shot]").check()
        self.find("[data-field=copy]").fill("Legacy draft")
        self.find("[data-field=title]").fill("Legacy title")
        self.attach(self.video)
        self.write_plans(self.plans)
        self.page.reload()
        self.check_preview(self.video)
        self.find("[data-act=preset]").click()
        expect(self.find("[data-field=title]")).to_have_value("Title fr")
        expect(self.find("[data-field=copy]")).to_have_value("fr #ski")
        expect(self.find("[data-shot]")).to_be_checked()
        self.find("[data-shot]").uncheck()
        self.find("[data-field=copy]").fill("Nouvel essai")
        self.find("[data-field=title]").fill("Titre modifié")
        self.find("[data-lang=voice]").select_option("fr")
        expect(self.find("[data-field=copy]")).to_have_value("fr #ski")
        expect(self.find("[data-act=use-video]")).to_have_count(0)
        self.find("[data-act=preset]").click()
        self.page.goto(self.server.local + "/")
        expect(self.find("[data-field=copy]")).to_have_value("Nouvel essai")
        expect(self.find("[data-field=title]")).to_have_value("Titre modifié")
        expect(self.find("[data-act=post]")).to_be_disabled()
        self.assertEqual(self.movies, [])
        self.find("[data-act=use-video]").click()
        movie = self.root / "second-es-fr.mp4"
        self.check_preview(movie)
        self.page.once("dialog", lambda p: p.accept())
        self.find("[data-act=mark]").click()
        expect(self.find("sb-posts [data-state]")).to_have_text("Publicerad")
        self.find("[data-lang=voice]").select_option("en")
        self.find("[data-lang=text]").select_option("en")
        self.check_preview(self.video)
        expect(self.find("[data-shot]")).not_to_be_checked()
        expect(self.find("[data-field=title]")).to_have_value("Legacy title")
        expect(self.find("[data-field=copy]")).to_have_value("Legacy draft")
        self.find("[data-act=preset]").click()
        expect(self.find("sb-posts [data-state]")).to_have_text("Publicerad")
        self.find("[data-act=mark]").click()
        self.check_preview(movie)
        self.assertEqual(self.movies, ["GET"])
        self.assertFalse(self.received)

    def test_mobile_deep_link_and_download(self):
        self.page.set_viewport_size({"width": 375, "height": 812})
        self.page.goto(self.server.local + "/?plan=second&voice=es&text=fr")
        expect(self.find(".post-beat b")).to_have_text("¿Dónde caí?")
        expect(self.find(".post-subtitle")).to_have_text("J’ai atterri où ?")
        expect(self.find(".post-hook")).to_have_text("Hook fr ici")
        thumb = self.find("[data-cover]")
        expect(thumb).to_have_js_property("naturalWidth", 90)
        expect(thumb).to_have_attribute("src", MOVIE.replace(".mp4", ".cover.jpg"))
        expect(thumb).to_be_visible()
        expect(self.find("sb-posts [data-state]")).to_have_text("Finns på Mac")
        self.assertLessEqual(thumb.bounding_box()["width"], 108)
        expect(self.find(".post-languages")).to_contain_text("syntetiska berättarrösten")
        expect(self.find(".post-languages")).not_to_contain_text("Spela in rösten")
        self.find("[data-act=script]").click()
        self.assertEqual(self.page.evaluate("window.copied"), "¿Dónde caí?")
        with self.page.expect_download() as result:
            self.find("[data-act=srt]").click()
        self.assertEqual(result.value.suggested_filename, "second-es-fr.srt")
        self.assertEqual(result.value.path().read_text(), self.plans[1]["locales"]["fr"]["srt"])
        links = self.find(".post-export a")
        expect(links.first).to_have_attribute("href", MOVIE)
        expect(links.last).to_have_attribute("href", MOVIE.replace(".mp4", ".cover.jpg"))
        self.assertFalse(self.movies)
        with self.page.expect_download() as cover:
            links.last.click()
        self.assertEqual(cover.value.path().read_bytes(), self.cover)
        with self.page.expect_download() as movie:
            links.first.click()
        self.assertEqual(movie.value.path().read_bytes(), self.video.read_bytes())
        self.assertEqual(self.page.evaluate("document.documentElement.scrollWidth - innerWidth"), 0)
        self.find("[data-lang=text]").select_option("en")
        self.page.reload()
        expect(self.find("[data-lang=text]")).to_have_value("en")
        expect(self.find(".post-languages")).to_contain_text("Spela in rösten på spanska")
        expect(self.find(".post-export")).to_have_count(0)
        expect(self.find("[data-lang=voice]")).to_have_value("es")
        self.assertEqual(self.movies, ["GET"])
        self.assertFalse(self.received)

    def test_missing_cover_falls_back_without_loading_movie(self):
        self.cover_path.unlink()
        self.page.goto(self.server.local + "/?plan=second&voice=es&text=fr")
        expect(self.find("[data-cover-error]")).to_be_visible()
        expect(self.find("[data-cover]")).to_be_hidden()
        expect(self.find(".post-hook")).to_have_text("Hook fr ici")
        self.find("[data-lang=text]").select_option("en")
        expect(self.find("[data-cover]")).to_have_count(0)
        expect(self.find("[data-cover-error]")).to_have_count(0)
        self.assertFalse(self.movies or self.received)

    def test_reject_invalid_import_and_isolate_handoff(self):
        self.page.goto(self.server.local)
        bad = dict(self.plans[1], exports={"es-fr": MOVIE + "?other"})
        self.find("[data-import]").set_input_files({
            "name": "bad.json", "mimeType": "application/json", "buffer": json.dumps([bad]).encode()})
        expect(self.find(".post-storage")).to_contain_text("Kunde inte läsa filen")
        self.find("[data-act=preset]").click()
        self.attach(self.video)
        self.find("[data-act=post]").click()
        expect(self.find("sb-posts [data-state]")).to_have_text("Förberedd")
        self.assertEqual(self.received[0][2], "fr #ski")
        self.find("[data-lang=voice]").select_option("fr")
        expect(self.find("sb-posts [data-state]")).to_have_text("Att spela in")
        expect(self.find("[data-field=copy]")).to_be_enabled()
        self.find("[data-act=preset]").click()
        expect(self.find("sb-posts [data-state]")).to_have_text("Förberedd")
        self.assertEqual(len(self.received), 1)

    def test_pages_never_exposes_local_exports(self):
        if not self.webkit:
            self.context.grant_permissions(["local-network-access"], origin=fixtures.bridge.PAGES)
        self.page.goto(fixtures.PAGES + "#posts")
        self.find("[data-list]").wait_for()
        # A manual import works even when HTTPS to local HTTP is blocked.
        denial = f"/{self.server.host}/plans due to access control checks."
        if self.webkit and denial in self.errors:
            self.errors.remove(denial)
        self.find("[data-import]").set_input_files({
            "name": "plans.json", "mimeType": "application/json", "buffer": json.dumps(self.plans).encode()})
        self.find("[data-pick='1']").click()
        self.find("[data-act=preset]").click()
        expect(self.find(".post-subtitle")).to_have_text("J’ai atterri où ?")
        expect(self.find(".post-export")).to_have_count(0)
        expect(self.find("[data-act=use-video]")).to_have_count(0)
        handoff = self.find(".post-languages a").last
        expect(handoff).to_have_attribute("href", self.server.local + "/?plan=second&voice=es&text=fr")
        expect(self.find("[data-cover]")).to_have_count(0)
        self.assertFalse(self.movies or self.received)
