"""Private, loopback-only bridge from Posts to an account-specific Chrome editor."""

import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import threading
import time
from contextlib import ExitStack, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

if __package__:
    from . import archive
    from .composer import prepare, valid_target
else:
    import archive
    from composer import prepare, valid_target

ROOT = Path.home() / "Library/Application Support/Shredbound Posts"
PAGES = "https://xoxy123.github.io"
MAX_VIDEO = 1024**3
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/posts.js": ("posts.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
}
ALLOWED_HEADERS = {"content-type", "x-shredbound-posts", "x-target", "x-caption"}


PUBLIC_API = re.compile(r"/(plans|prepare|status/[0-9a-f]{32})")
LOCAL_EDIT = re.compile(r"/edits/([a-z0-9-]{1,72})/([a-z]{2}-[a-z]{2})(\.mp4|\.cover\.jpg)")


@contextmanager
def local_file(root, *parts):
    # Resolve each validated component relative to an already open directory.
    # No path can be replaced by a symlink between checking it and opening it.
    with ExitStack() as stack:
        parent = None
        for directory in (root, *parts[:-1]):
            parent = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            stack.callback(os.close, parent)
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        stack.callback(os.close, fd)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("Expected a regular file")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            yield stream


def load_plans(root):
    with local_file(root, "plans.json") as manifest:
        plans = json.load(manifest)
    if not isinstance(plans, list):
        raise ValueError("Invalid plan list")
    return plans


class Bridge(ThreadingHTTPServer):
    def __init__(self, root=ROOT, port=47328):
        super().__init__(("127.0.0.1", port), Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.local = f"http://{self.host}"
        self.root = root
        self.uploads = root / "staging"
        self.uploads.mkdir(mode=0o700, parents=True, exist_ok=True)
        # The port is already exclusively bound. Recover only our own interrupted copies.
        for path in self.uploads.iterdir():
            if re.fullmatch(r"draft-[0-9a-f]{32}\.(mp4|mov)", path.name) and path.is_file():
                path.unlink()
        self.lock = threading.Lock()
        self.busy = set()
        self.archive_lock = threading.Lock()
        self.jobs = {}

    def status(self, key):
        with self.lock:
            self.expire()
            return self.jobs.get(key, (None, None))[1]

    def expire(self):
        now = time.monotonic()
        for key, (expiry, _) in list(self.jobs.items()):
            if expiry < now:
                del self.jobs[key]

    def update(self, key, stage, message, active=True):
        with self.lock:
            self.expire()
            expiry = float("inf") if active else time.monotonic() + 900
            self.jobs[key] = expiry, {"stage": stage, "message": message, "active": active}

    def release(self, target, path):
        with self.lock:
            self.busy.discard(target)
        path.unlink(missing_ok=True)

    def run_editor(self, key, target, path, caption):
        def report(stage, message):
            self.update(key, stage, message)

        try:
            prepare(target, path, caption, self.root / "profiles", report)
        except Exception:
            report("error", "Kunde inte öppna redigeraren. Försök igen.")
        finally:
            previous = self.status(key)
            self.release(target, path)
            if previous["stage"] == "error":
                self.update(key, "error", previous["message"], False)
            else:
                self.update(key, "closed", "Chrome har stängts. Kontrollera själv om inlägget publicerats.", False)


class Handler(BaseHTTPRequestHandler):
    timeout = 45

    def log_message(self, *args):
        # Request paths contain private job IDs.
        pass

    def reply(self, code, data=None, mime="application/json; charset=utf-8"):
        if isinstance(data, str):
            data = {"error": data}
        body = b"" if data is None else data if isinstance(data, bytes) else json.dumps(
            data, allow_nan=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; frame-ancestors 'none'; object-src 'none'; "
                         "frame-src https://shredbound-dashboard.gabriel-erikss137086.chatgpt.site; "
                         "base-uri 'none'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
                         "font-src 'self' https://fonts.gstatic.com; media-src 'self' blob:; img-src 'self' blob:")
        self.send_header("Vary", "Origin")
        if (PUBLIC_API.fullmatch(self.path) and self.headers.get_all("Origin") == [PAGES]
                and self.headers.get_all("Host") == [self.server.host]):
            self.send_header("Access-Control-Allow-Origin", PAGES)
            if code == 204:
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", ", ".join(sorted(ALLOWED_HEADERS)))
                self.send_header("Access-Control-Allow-Private-Network", "true")
        self.end_headers()
        if body:
            self.wfile.write(body)
        # A TCP reset from closing with unread data hides 409 and other errors
        # for large videos. Drain only validated, bounded-size requests.
        if code >= 400 and getattr(self, "remaining", 0):
            self.connection.settimeout(2)
            try:
                while self.remaining:
                    chunk = self.rfile.read(min(1024 * 1024, self.remaining))
                    if not chunk:
                        break
                    self.remaining -= len(chunk)
            except OSError:
                pass

    def allowed(self):
        if self.headers.get_all("Host") != [self.server.host]:
            return False
        origin = self.headers.get_all("Origin")
        if origin is None and self.command == "GET":
            # Browsers normally omit Origin on a same-origin GET.
            return (self.headers.get("Sec-Fetch-Site") == "same-origin" or
                    self.headers.get("Referer", "").startswith(self.server.local + "/"))
        return origin in ([PAGES], [self.server.local])

    def api(self):
        return (self.allowed() and self.headers.get_all("X-Shredbound-Posts") == ["1"]
                and "Authorization" not in self.headers and "Cookie" not in self.headers)

    def do_OPTIONS(self):
        method = "POST" if self.path == "/prepare" else "GET"
        headers = {h.strip().lower() for h in self.headers.get("Access-Control-Request-Headers", "").split(",")}
        if (not self.allowed() or self.headers.get("Access-Control-Request-Method") != method or
                not PUBLIC_API.fullmatch(self.path) or
                not headers <= ALLOWED_HEADERS or "x-shredbound-posts" not in headers):
            return self.reply(403, "Åtkomst nekad.")
        self.reply(204)

    def download_edit(self):
        # Browser GETs generally carry Sec-Fetch-Site but no Origin. If both
        # are present they must agree. The hosted dashboard cannot fetch edits.
        origin, site = self.headers.get_all("Origin"), self.headers.get_all("Sec-Fetch-Site")
        if (self.headers.get_all("Host") != [self.server.host] or
                origin not in (None, [self.server.local]) or site not in (None, ["same-origin"]) or
                (origin is None and site is None)):
            return self.reply(403, "Öppna Posts på din Mac.")
        match = LOCAL_EDIT.fullmatch(self.path)
        if not match:
            return self.reply(404, "Filen saknas.")
        slug, pair, suffix = match.groups()
        movie = f"/edits/{slug}/{pair}.mp4"
        try:
            plans = load_plans(self.server.root)
            if not any(isinstance(p, dict) and p.get("id") == slug
                       and isinstance(p.get("exports"), dict) and p["exports"].get(pair) == movie
                       for p in plans):
                return self.reply(404, "Filen saknas.")
            with local_file(self.server.root, "edits", slug, pair + suffix) as stream:
                size = os.fstat(stream.fileno()).st_size
                if not size:
                    return self.reply(404, "Filen saknas.")
                self.send_response(200)
                self.send_header("Content-Type", "video/mp4" if suffix == ".mp4" else "image/jpeg")
                self.send_header("Content-Length", str(size))
                self.send_header("Content-Disposition", f'attachment; filename="{slug}-{pair}{suffix}"')
                self.send_header("Cache-Control", "private, no-store")
                self.send_header("Cross-Origin-Resource-Policy", "same-origin")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                shutil.copyfileobj(stream, self.wfile, length=1024 * 1024)
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except (OSError, ValueError):
            return self.reply(404, "Filen saknas.")

    def do_GET(self):
        if self.path.startswith("/edits/"):
            return self.download_edit()
        if re.fullmatch(r"/\?plan=[a-z0-9-]{1,72}(?:&voice=[a-z]{2}&text=[a-z]{2})?", self.path):
            self.path = "/"
        if self.path in ASSETS:
            if self.headers.get_all("Host") != [self.server.host]:
                return self.reply(403, "Åtkomst nekad.")
            name, mime = ASSETS[self.path]
            try:
                asset = (self.server.root / "site" / name).read_bytes()
            except OSError:
                return self.reply(404, "Filen saknas.")
            return self.reply(200, asset, mime)
        if not self.api():
            return self.reply(403, "Åtkomst nekad.")
        if self.path == "/archive":
            if self.headers.get("Origin", self.server.local) != self.server.local:
                return self.reply(403, "Öppna Posts på din Mac.")
            try:
                return self.reply(200, archive.listing(self.server.root))
            except (OSError, ValueError):
                return self.reply(503, "Kontrollera Drive-mapparna.")
        if self.path == "/plans":
            try:
                return self.reply(200, load_plans(self.server.root))
            except FileNotFoundError:
                return self.reply(200, [])
            except (OSError, ValueError):
                return self.reply(500, "Kunde inte läsa inspelningslistan.")
        if re.fullmatch("/status/[0-9a-f]{32}", self.path):
            status = self.server.status(self.path.split("/")[-1])
            if status:
                return self.reply(200, status)
        self.reply(404, "Hittades inte.")

    def archive_take(self, slug):
        if self.headers.get_all("Origin") != [self.server.local]:
            return self.reply(403, "Öppna Posts på din Mac.")
        if (any(len(self.headers.get_all(k, [])) != 1 for k in (
                "Content-Type", "Content-Length", "X-File-Name", "X-Upload-Id"))
                or "Transfer-Encoding" in self.headers
                or self.headers.get_content_type() != "application/octet-stream"):
            return self.reply(400, "Ofullständig begäran.")
        length = self.headers["Content-Length"]
        if not re.fullmatch("[0-9]{1,11}", length) or not 0 < int(length) <= archive.LIMIT:
            return self.reply(413, "Välj en fil på högst 20 GiB.")
        ticket = self.headers["X-Upload-Id"]
        try:
            if not re.fullmatch("[a-f0-9]{32}", ticket):
                raise ValueError
            name = archive.filename(self.headers["X-File-Name"])
            pair = archive.config(self.server.root).get(slug)
        except (ValueError, OSError):
            return self.reply(400, "Kontrollera filnamn och Drive-mappar.")
        if not pair:
            return self.reply(404, "Inspelningsmappen saknas.")
        if not self.server.archive_lock.acquire(blocking=False):
            return self.reply(409, "En annan fil laddas upp. Försök igen när den är klar.")
        try:
            result = archive.store(self.server.root, slug, pair, name, int(length), self.rfile, ticket)
        except (ValueError, OSError, EOFError, subprocess.SubprocessError):
            return self.reply(503, "Två kopior kunde inte verifieras. Behåll filen och försök igen.")
        finally:
            self.server.archive_lock.release()
        self.reply(200, result)

    def do_POST(self):
        if not self.api():
            return self.reply(403, "Åtkomst nekad.")
        if re.fullmatch("/archive/[a-z0-9-]{1,72}", self.path):
            return self.archive_take(self.path.split("/")[-1])
        if self.path != "/prepare":
            return self.reply(404, "Hittades inte.")
        if any(len(self.headers.get_all(k, [])) != 1 for k in (
                "Content-Type", "Content-Length", "X-Target", "X-Caption")) or "Transfer-Encoding" in self.headers:
            return self.reply(400, "Ofullständig begäran.")
        size = self.headers["Content-Length"]
        if not re.fullmatch(r"[0-9]{1,10}", size) or not 12 <= int(size) <= MAX_VIDEO:
            return self.reply(413, "Välj en video på högst 1 GiB.")
        self.remaining = int(size)
        target = self.headers["X-Target"]
        if not valid_target(target):
            return self.reply(400, "Välj ett Shredbound-konto.")
        raw = self.headers["X-Caption"]
        try:
            if not raw.isascii() or re.search(r"%(?![0-9a-fA-F]{2})", raw):
                raise ValueError()
            caption = unquote(raw, errors="strict")
            if len(caption) > 2200 or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", caption):
                raise ValueError()
        except ValueError:
            return self.reply(400, "Kontrollera inläggstexten. Högst 2 200 tecken.")
        if target.startswith("youtube:"):
            title = caption.split("\n", 1)[0].strip()
            if not 1 <= len(title) <= 100 or any(c in caption for c in "<>"):
                return self.reply(400, "Skriv en YouTube-titel på 1–100 tecken på första raden. Undvik < och >.")
        mime = self.headers.get_content_type()
        if mime not in {"video/mp4", "video/quicktime", "application/octet-stream"}:
            return self.reply(415, "Välj en MP4- eller MOV-fil.")
        with self.server.lock:
            busy = target in self.server.busy
            if not busy:
                self.server.busy.add(target)
        if busy:
            return self.reply(409, "Kontot används redan. Stäng det öppna Chrome-fönstret för kontot först.")

        key = secrets.token_hex(16)
        ext = ".mov" if mime == "video/quicktime" else ".mp4"
        path = self.server.uploads / ("draft-" + secrets.token_hex(16) + ext)
        started = False
        try:
            prefix = self.rfile.read(12)
            self.remaining -= len(prefix)
            if len(prefix) != 12 or prefix[4:8] != b"ftyp":
                return self.reply(415, "Välj en MP4- eller MOV-fil.")
            with path.open("xb") as f:
                f.write(prefix)
                while self.remaining:
                    chunk = self.rfile.read(min(1024 * 1024, self.remaining))
                    if not chunk:
                        return self.reply(400, "Överföringen avbröts.")
                    self.remaining -= len(chunk)
                    f.write(chunk)
            self.server.update(key, "login", "Öppnar Chrome för inloggning.")
            threading.Thread(target=self.server.run_editor, args=(key, target, path, caption), daemon=True).start()
            started = True
        except (OSError, RuntimeError):
            return self.reply(503, "Kunde inte förbereda videon. Kontrollera ledigt utrymme och försök igen.")
        finally:
            if not started:
                with self.server.lock:
                    self.server.jobs.pop(key, None)
                self.server.release(target, path)
        self.reply(202, {"id": key})


if __name__ == "__main__":
    os.umask(0o077)
    with Bridge() as server:
        server.serve_forever()
