"""Install the Shredbound Posts companion for this macOS user only."""

import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path.home() / "Library/Application Support/Shredbound Posts"
HERE = Path(__file__).resolve().parent
LABEL = "local.shredbound.posts"
AGENT = Path.home() / "Library/LaunchAgents" / (LABEL + ".plist")


def install():
    if sys.platform != "darwin":
        raise SystemExit("Run this installer on macOS.")
    import playwright.sync_api  # noqa: F401
    os.umask(0o077)
    site = ROOT / "site"
    site.mkdir(mode=0o700, parents=True, exist_ok=True)
    if any((ROOT / "staging").glob("draft-*")):
        raise SystemExit("Close the active Posts editor before updating the helper.")
    for file in ("bridge.py", "composer.py", "archive.py", "render_cut.py"):
        shutil.copyfile(HERE / file, ROOT / file)
    for file in ("posts.js", "style.css", "favicon.svg"):
        shutil.copyfile(HERE.parent / "src" / file, site / file)
    shutil.copyfile(HERE / "index.html", site / "index.html")
    AGENT.parent.mkdir(parents=True, exist_ok=True)
    config = {
        "Label": LABEL,
        "ProgramArguments": [sys.executable, "-B", str(ROOT / "bridge.py")],
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "ThrottleInterval": 15,
        "StandardErrorPath": str(ROOT / "helper-errors.log"),
    }
    domain = f"gui/{os.getuid()}"
    name = f"{domain}/{LABEL}"
    if subprocess.run(["launchctl", "print", name], capture_output=True).returncode == 0:
        subprocess.run(["launchctl", "bootout", name], check=True)
    AGENT.write_bytes(plistlib.dumps(config))
    subprocess.run(["launchctl", "bootstrap", domain, str(AGENT)], check=True)
    print("Posts available at http://127.0.0.1:47328/")


if __name__ == "__main__":
    install()
