"""Archive raw footage to a fixed pair of private Drive folders without a disk spool."""
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from urllib.parse import unquote

LIMIT = 20 * 1024**3
MEDIA = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".wav", ".m4a", ".aac",
         ".mp3", ".flac", ".aiff", ".ogg"}


def filename(encoded):
    if not encoded.isascii() or re.search(r"%(?![a-fA-F0-9]{2})", encoded):
        raise ValueError
    name = unquote(encoded, errors="strict")
    if (not 1 <= len(name) <= 220 or re.search(r"[/\\:\x00-\x1f\x7f]", name)
            or Path(name).suffix.lower() not in MEDIA):
        raise ValueError
    return name


def config(root):
    path = root / "archive.json"
    data = json.loads(path.read_text()) if path.exists() else {}
    folders = set()
    if not isinstance(data, dict):
        raise ValueError
    for key, pair in data.items():
        if not re.fullmatch("[a-z0-9-]{1,72}", key) or not isinstance(pair, dict):
            raise ValueError
        for field in ("source", "recovery"):
            folder = pair.get(field)
            if (not isinstance(folder, str) or not re.fullmatch("[a-zA-Z0-9_-]{10,150}", folder)
                    or folder in folders):
                raise ValueError
            folders.add(folder)
    return data


def receipts(root, slug):
    return root / "archive-receipts" / slug


def count(root, slug):
    return len(list(receipts(root, slug).glob("*.json")))


def listing(root):
    return {"plans": {slug: {"url": "https://drive.google.com/drive/folders/" + pair["source"],
                             "count": count(root, slug)} for slug, pair in config(root).items()}}


def remote(folder, name):
    return "gdrive,root_folder_id=" + folder + ":" + name


def command(*args):
    binary = next((p for p in ("/opt/homebrew/bin/rclone", "/usr/local/bin/rclone")
                   if os.access(p, os.X_OK)), None)
    if not binary:
        raise FileNotFoundError
    return [binary, "--drive-skip-shortcuts", "--timeout=2m", "--low-level-retries=12",
            "--retries=1", *args]


def run(*args):
    return subprocess.run(command(*args), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, check=True, timeout=360).stdout


def transfer(target, size, stream, resume):
    # --size streams through the Drive resumable upload API. Never buffer a whole take.
    digest = hashlib.md5(usedforsecurity=False)
    proc = None
    try:
        if not resume:
            proc = subprocess.Popen(command("rcat", target, "--size", str(size), "--immutable"),
                                    stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL)
        left = size
        while left:
            chunk = stream.read(min(left, 1024**2))
            if not chunk:
                raise EOFError
            left -= len(chunk)
            digest.update(chunk)
            if proc:
                proc.stdin.write(chunk)
        if proc:
            proc.stdin.close()
            if proc.wait(timeout=360):
                raise OSError
        return digest.hexdigest()
    finally:
        if proc and proc.poll() is None:
            proc.kill()
            proc.wait()
        if proc and not proc.stdin.closed:
            try:
                proc.stdin.close()
            except OSError:
                pass


def verify(target, size, md5):
    result = json.loads(run("lsjson", "--stat", "--hash", target))
    if (not result.get("ID") or result.get("IsDir") or result.get("Size") != size
            or result.get("Hashes", {}).get("md5") != md5):
        raise OSError
    return result["ID"]


def store(root, slug, pair, name, size, stream, ticket):
    directory = receipts(root, slug)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    receipt = directory / (ticket + ".json")
    pending = directory / (ticket + ".pending")
    saved = receipt if receipt.exists() else pending
    existing = json.loads(saved.read_text()) if saved.exists() else None
    if existing and (existing["name"] != name or existing["size"] != size):
        raise ValueError
    # The random suffix is chosen locally. Two cameras can produce the same filename.
    if existing:
        stored = existing["stored"]
    else:
        stored = Path(name).stem + " - " + os.urandom(12).hex() + Path(name).suffix
    source = remote(pair["source"], stored)
    backup = remote(pair["recovery"], stored)
    md5 = transfer(source, size, stream, bool(existing))
    if existing and existing["md5"] != md5:
        raise ValueError
    first = verify(source, size, md5)
    data = dict(name=name, stored=stored, size=size, md5=md5, original=first)
    if not receipt.exists():
        pending.write_text(json.dumps(data))
        run("copyto", source, backup, "--server-side-across-configs", "--immutable", "--checksum")
    second = verify(backup, size, md5)
    if first == second:
        raise OSError
    if not receipt.exists():
        pending.write_text(json.dumps(dict(data, recovery=second)))
        pending.replace(receipt)
    return {"name": name, "count": count(root, slug)}
