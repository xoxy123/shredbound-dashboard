"""Prepare a video in a dedicated Chrome window. The user does all publishing."""

import re
import time
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from playwright.sync_api import Error, Locator, Page, sync_playwright

TARGETS = {
    "instagram:shredbound.game",
    "tiktok:shredbound.official",
    "tiktok:shredbound.clips",
    "youtube:shredbound",
}
IG = "https://www.instagram.com"
TT = "https://www.tiktok.com"
YT = "https://www.youtube.com"
STUDIO = "https://studio.youtube.com"
UPLOAD = TT + "/tiktokstudio/upload"
Report = Callable[[str, str], None]


def valid_target(target: str) -> bool:
    return isinstance(target, str) and target in TARGETS


class Manual(Exception):
    """Leave the editor open when an operation cannot be verified."""


def _check_origin(page: Page, origin: str) -> None:
    if not page.url.startswith(origin + "/"):
        raise Manual("Kontrollera webbadressen. Fortsätt själv i rätt fönster.")


def _identity(page: Page, origin: str) -> set[str]:
    """Only read the visible, signed-in profile control. Ignore feed links."""
    _check_origin(page, origin)
    if origin == YT:
        header = page.locator("ytd-active-account-header-renderer:visible")
        if not header.count():
            avatar = page.locator("ytd-masthead button#avatar-btn:visible")
            if not avatar.count():
                return set()
            _navigate(page, avatar, YT)
            header.wait_for(timeout=8000)
        active = _one(header, "Kontrollera aktiv kanal i YouTube.").locator("#channel-handle:visible")
        active.wait_for(timeout=5000)
        _check_origin(page, YT)
        name = active.inner_text().strip().lower()
        if not re.fullmatch(r"@[a-z0-9_.-]{1,30}", name):
            raise Manual("Kunde inte bekräfta kanalnamnet i kontomenyn.")
        return {name[1:]}
    links = page.locator("a[href]:visible").filter(
        has_text=re.compile(r"^\s*(?:profile|profil|min profil|view profile|visa profil)\s*$", re.I)
    ).or_(page.locator(
        'a[aria-label="Profile" i]:visible, a[aria-label="Profil" i]:visible, '
        'a[data-e2e="nav-profile"]:visible, a[data-e2e="profile-icon"]:visible, '
        '[data-e2e="nav-profile"] a:visible, a:visible:has(svg[aria-label="Profile" i]), '
        'a:visible:has(svg[aria-label="Profil" i]), '
        'nav a:visible:has(img[alt*="profile picture" i]), '
        'nav a:visible:has(img[alt*="profilbild" i])'
    ))
    hrefs = links.evaluate_all("""links => links.filter(a =>
        !a.closest('article, main, [role=main], [role=dialog], [role=article]'))
        .map(a => a.href)""")
    path = r"/([a-z0-9_.]+)/?" if origin == IG else r"/@([a-z0-9_.]+)/?"
    accounts = set()
    for href in hrefs:
        if href.startswith(origin + "/") and (match := re.fullmatch(path, urlsplit(href).path.lower())):
            accounts.add(match[1])
    return accounts


def _verify(page: Page, origin: str, handle: str, *, login=False) -> None:
    deadline = time.monotonic() + (600 if login else 15)
    while time.monotonic() < deadline:
        # Redirects to external sign-in or two-factor checks are entirely manual.
        if page.url.startswith(origin + "/"):
            try:
                accounts = _identity(page, origin)
            except Error:
                # The sign-in redirect may replace the document mid-check.
                if not login or page.is_closed():
                    raise
                page.wait_for_timeout(500)
                continue
            if accounts == {handle}:
                return
            if accounts:
                raise Manual(f"Fel eller oklart konto. Byt till @{handle}, stäng fönstret och försök igen. Ingen fil bifogades.")
        elif not login:
            _check_origin(page, origin)
        page.wait_for_timeout(500)
    raise Manual(f"Kunde inte bekräfta @{handle}. Kontrollera profilen och välj filen själv.")


def _one(locator: Locator, reason: str) -> Locator:
    if locator.count() != 1:
        raise Manual(reason)
    return locator


def _button(scope: Locator, name: str) -> Locator:
    # A strict list of navigation controls. No generic "primary" or submit click.
    return scope.locator('button:not([type=submit]):visible, [role=button]:not([type=submit]):visible, '
                         'a:visible, [role=link]:visible').filter(has_text=re.compile(
                             r"^\s*(?:" + name + r")\s*$", re.I))


def _navigate(page: Page, control: Locator, origin: str = IG) -> None:
    """Never activate form submissions, even if mislabeled as navigation."""
    element = control.element_handle()
    _check_origin(page, origin)
    if element.evaluate("""el => {
        const button = el.closest('button, input');
        return Boolean(button?.form && button.type === 'submit');
    }"""):
        raise Manual("Kontrollera knappen och fortsätt själv.")
    element.click()


def _instagram(page: Page, report: Report) -> Locator:
    _check_origin(page, IG)
    dialog = page.locator('[role=dialog]:visible')
    if dialog.count():
        report("preparing", "Stäng inloggningsfrågor i Chrome. Jag väntar innan jag öppnar Skapa.")
        dialog.wait_for(state="hidden", timeout=60000)
    create = _button(page.locator("body"), "Create|Skapa")
    if not create.count():
        create = page.locator('a:visible, [role=button]:visible').filter(
            has=page.locator('svg[aria-label="New post"], svg[aria-label="Nytt inlägg"]')
        )
    _navigate(page, _one(create, "Öppna Skapa → Inlägg i Instagram och välj filen själv."))
    picker = dialog.filter(has=page.locator('input[type=file]'))
    if not picker.count():
        report("preparing", "Välj Inlägg i menyn Skapa om Instagram frågar. Vänta sedan med att välja fil.")
    picker.wait_for(timeout=90000)
    _one(dialog, "Flera dialoger är öppna. Kontrollera vilken som gäller.")
    return picker


def _channel_id(page: Page, handle: str) -> str:
    """Studio uses a channel ID in the URL. Map the verified handle to its public ID."""
    page.goto(YT + "/@" + handle, wait_until="domcontentloaded", timeout=30000)
    _check_origin(page, YT)
    if urlsplit(page.url).path.rstrip("/").lower() != "/@" + handle:
        raise Manual("YouTube öppnade en annan kanal. Ingen fil bifogades.")
    metadata = page.locator("head link[rel=canonical], head link[itemprop=url], head meta[itemprop=channelId]")
    metadata.first.wait_for(state="attached", timeout=8000)
    values = metadata.evaluate_all("els => els.map(el => el.href || el.content || '')")
    ids = {m[1] for value in values if (m := re.fullmatch(
        r"(?:https://www\.youtube\.com/channel/)?(UC[A-Za-z0-9_-]{22})/?", value))}
    if len(ids) != 1:
        raise Manual("Kunde inte bekräfta kanalens ID. Kontrollera kanalen innan du väljer fil.")
    return ids.pop()


def _editor_guard(page: Page, origin: str, channel: str | None) -> None:
    _check_origin(page, STUDIO if origin == YT else origin)
    if len(page.context.pages) != 1:
        raise Manual("Flera flikar är öppna. Kontrollera kontot och fortsätt i rätt flik.")
    path = urlsplit(page.url).path.rstrip("/")
    if origin == YT:
        if not channel or path not in {f"/channel/{channel}{end}" for end in ("", "/videos", "/videos/upload")}:
            raise Manual("Fel kanal i Studio. Kontrollera kanalen och fortsätt själv.")
    elif origin == TT:
        if path != "/tiktokstudio/upload" or page.locator('[role=dialog]:visible').count():
            raise Manual("Öppna en tom uppladdning i TikTok Studio.")
    elif path or page.locator('[role=dialog]:visible').count() != 1:
        raise Manual("Öppna ett nytt inlägg från Instagrams startsida.")


def _choose_video(page: Page, editor: Locator, origin: str, handle: str, video: Path,
                  channel: str | None = None) -> None:
    # React menus can retain stale account details. Verify the active session in
    # a newly loaded home tab immediately before supplying any local file.
    _editor_guard(page, origin, channel)
    check = page.context.new_page()
    try:
        check.goto(origin + "/", wait_until="domcontentloaded")
        _verify(check, origin, handle)
        if origin == YT and _channel_id(check, handle) != channel:
            raise Manual("YouTube-kanalen byttes. Ingen fil bifogades.")
    finally:
        check.close()
    _editor_guard(page, origin, channel)
    if origin == IG and not editor.get_by_text(re.compile(
        r"^(Create new (?:post|reel)|Select from computer|Skapa nytt (?:inlägg|reels-klipp)|Välj från datorn?)$", re.I
    )).filter(visible=True).count():
        raise Manual("Kunde inte verifiera att du skapar ett nytt inlägg. Välj videon själv.")
    accounts = _identity(page, origin) if origin != YT else set()
    if accounts and accounts != {handle}:
        raise Manual(f"Kontot i redigeraren stämmer inte med @{handle}. Ingen fil bifogades.")
    if editor.locator('video:visible, textarea:visible, [contenteditable=true]:visible').count():
        raise Manual("Redigeraren innehåller redan material. Välj fil själv.")
    picker = "ytcp-uploads-file-picker input[type=file]" if origin == YT else "input[type=file]"
    field = _one(editor.locator(picker), "Välj videon själv i uppladdningsrutan.").element_handle()
    accept = (field.get_attribute("accept") or "").lower()
    # Studio scopes its video picker in a dedicated element, sometimes without accept.
    accepted = (origin == YT and not accept) or any(t in accept for t in ("video/", ".mp4", ".mov"))
    if not accepted or field.input_value():
        raise Manual("Hittade inget tomt videofält. Välj fil själv.")
    _editor_guard(page, origin, channel)
    # Keep the exact checked element; never re-resolve to a replacement page.
    field.set_input_files(video)


def _framing(page: Page, dialog: Locator) -> None:
    dialog.locator("video:visible").first.wait_for(timeout=60000)
    crop = dialog.locator('button:visible, [role=button]:visible').filter(
        has=page.locator('svg[aria-label*="crop" i], svg[aria-label*="beskär" i], '
                         'svg[aria-label*="aspect ratio" i], svg[aria-label*="bildformat" i]')
    ).or_(dialog.locator('[aria-label="Select crop"]:visible:not(svg), [aria-label="Välj beskärning"]:visible:not(svg)'))
    _navigate(page, _one(crop, "Välj Original i beskärningen och fortsätt själv."))
    original = _button(dialog, "Original|Ursprunglig")
    original.wait_for(timeout=5000)
    _navigate(page, original)


def _caption(page: Page, origin: str, video: Path, caption: str) -> None:
    scope = page.locator('[role=dialog]:visible' if origin == IG else "body")
    if origin == IG:
        _framing(page, scope)
        field = scope.locator('textarea:visible, [contenteditable=true][role=textbox]:visible')
        for _ in range(2):
            if field.count():
                break
            _check_origin(page, IG)
            nxt = _button(scope, "Next|Nästa")
            nxt.wait_for(timeout=30000)
            _navigate(page, nxt)
            page.wait_for_timeout(600)
    else:
        field = scope.locator('.public-DraftEditor-content[contenteditable=true]:visible, '
                              '[data-e2e="caption-editor"] [contenteditable=true]:visible, '
                              '[data-e2e="caption-editor"][contenteditable=true]:visible, '
                              'textarea[placeholder*="caption" i]:visible, textarea[placeholder*="beskrivning" i]:visible')
    field.wait_for(timeout=90000)
    # Observe a review control to distinguish the composer from unrelated
    # text boxes. Never activate this control.
    review = "Share|Dela" if origin == IG else "Post|Publish|Publicera"
    scope.get_by_text(re.compile("^(?:" + review + ")$", re.I)).filter(visible=True).first.wait_for(timeout=10000)
    _check_origin(page, origin)
    text = field.input_value if field.evaluate("el => el.tagName === 'TEXTAREA'") else field.inner_text
    if text().strip() not in (("", video.name, video.stem) if origin == TT else ("",)):
        raise Manual("Fältet innehåller redan text. Kopiera inläggstexten från Posts och kontrollera den själv.")
    field.fill(caption)
    page.wait_for_timeout(500)
    _check_origin(page, origin)
    if text().strip() != caption.strip():
        raise Manual("Kontrollera inläggstexten. Kopiera den från Posts vid behov.")


def _youtube_details(page: Page, editor: Locator, channel: str, video: Path, caption: str) -> None:
    title, _, description = caption.partition("\n")
    fields = [
        (editor.locator("#title-textarea #textbox[contenteditable=true]:visible"),
         title.strip(), {"", video.name, video.stem, re.sub(r"[-_]", " ", video.stem)}),
        (editor.locator("#description-textarea #textbox[contenteditable=true]:visible"),
         description.strip(), {""}),
    ]
    # Check both fields before touching either. Preserve the channel's defaults.
    for field, text, defaults in fields:
        field.wait_for(timeout=90000)
        _editor_guard(page, YT, channel)
        if field.inner_text().strip() not in defaults | {text}:
            raise Manual("Det finns redan text i Studio. Kontrollera titel och beskrivning själv.")
    for field, text, defaults in fields:
        _editor_guard(page, YT, channel)
        current = field.inner_text().strip()
        if current != text and current in defaults:
            field.fill(text)
            page.wait_for_timeout(400)
        _editor_guard(page, YT, channel)
        if field.inner_text().strip() != text:
            raise Manual("Kontrollera titel och beskrivning i Studio. Kopiera från Posts vid behov.")


def _prepare_page(page: Page, target: str, video: Path, caption: str, report: Report) -> None:
    platform, handle = target.split(":")
    origin = {"instagram": IG, "tiktok": TT, "youtube": YT}[platform]
    login = {IG: "/", TT: "/login?redirect_url=https%3A%2F%2Fwww.tiktok.com%2F", YT: "/signin?next=%2F"}
    page.set_default_timeout(10000)
    report("login", f"Logga in som @{handle} i Chrome. Slutför eventuell verifiering där.")
    page.goto(origin + login[origin], wait_until="domcontentloaded", timeout=45000)
    _verify(page, origin, handle, login=True)
    report("preparing", f"Kontrollerar @{handle} och öppnar en ny uppladdning.")
    channel = None
    if origin == IG:
        editor = _instagram(page, report)
    elif origin == YT:
        channel = _channel_id(page, handle)
        page.goto(YT + "/upload", wait_until="domcontentloaded", timeout=45000)
        page.wait_for_url(STUDIO + "/**", wait_until="domcontentloaded", timeout=30000)
        editor = page.locator("ytcp-uploads-dialog:visible")
        editor.locator("ytcp-uploads-file-picker input[type=file]").wait_for(state="attached", timeout=30000)
    else:
        page.goto(UPLOAD, wait_until="domcontentloaded", timeout=45000)
        _check_origin(page, TT)
        editor = page.locator("body")
        editor.locator("input[type=file]").wait_for(state="attached", timeout=30000)
    _choose_video(page, editor, origin, handle, video, channel)
    report("preparing", "Videon är vald. Förbereder texten i Chrome.")
    if origin == YT:
        _youtube_details(page, editor, channel, video, caption)
        report("review", f"Kontrollera @{handle}, titel och beskrivning. Välj målgrupp och synlighet i Studio. Du publicerar själv.")
        return
    _caption(page, origin, video, caption)
    report("review", f"Kontrollera @{handle}, uppladdning, utsnitt och text i Chrome. Du publicerar själv.")


def prepare(target: str, video: Path, caption: str, profile: Path, report: Report) -> None:
    """Block until the user closes Chrome. Never read passwords or session tokens."""
    if not valid_target(target) or not video.is_file():
        report("error", "Kontrollera konto och videofil.")
        return
    if target.startswith("youtube:") and (not 1 <= len(caption.partition("\n")[0].strip()) <= 100
                                           or len(caption) > 2200 or re.search("[<>]", caption)):
        report("error", "Ange en titel på 1–100 tecken och högst 2 200 tecken totalt. Undvik < och >.")
        return
    directory = profile / target.replace(":", "-")
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with sync_playwright() as pw:
            context = pw.chromium.launch_persistent_context(
                directory, channel="chrome", headless=False, no_viewport=True,
                chromium_sandbox=True, args=["--window-size=1360,900"],
            )
            try:
                if len(context.pages) != 1 or context.pages[0].url != "about:blank":
                    raise Manual("Chrome återställde tidigare flikar. Stäng dem och försök igen.")
                _prepare_page(context.pages[0], target, video, caption, report)
            except Manual as exc:
                report("manual", str(exc))
            except Error:
                report("manual", "Kontrollera konto och video i Chrome. Slutför själv med texten från Posts eller stäng och försök igen.")
            # Keep the persistent context alive for human review and publishing.
            while context.pages:
                try:
                    context.pages[0].wait_for_event("close", timeout=0)
                except Error:
                    break
    except (OSError, Error):
        report("error", "Kunde inte öppna Chrome. Stäng eventuella fönster för det här kontot och försök igen.")
