"""Starts the program. The only place that knows which platform and which model are used."""

import argparse
import logging
import socket
import sqlite3
import sys
import time
from pathlib import Path
from threading import Thread

from comment_agent.desk import Desk
from comment_agent.drafter import Draft, Drafter, Kind
from comment_agent.fake_drafter import FakeDrafter
from comment_agent.fake_platform import FakePlatform
from comment_agent.sample import SAMPLE_COMMENTS, SAMPLE_DRAFTS
from comment_agent.store import Store
from comment_agent.video_platform import NotAvailable, Platform
from comment_agent.web import create_app

log = logging.getLogger(__name__)

# In the project folder, wherever the program is started from. Git ignores everything in "data".
# Delete the file to get the sample comments back.
PROJECT = Path(__file__).parents[2]
DATABASE = PROJECT / "data" / "sample.sqlite3"
# Its own file. Otherwise the kept drafts of the fake model would take the place of the real ones.
CLAUDE_DATABASE = PROJECT / "data" / "sample-claude.sqlite3"
# Git ignores this folder too.
PRIVATE = PROJECT / "private"
# 127.0.0.1 means: reachable from this computer only.
HOST = "127.0.0.1"
PORT = 5000


def read_persona(folder: Path) -> str:
    """The owner's own persona, or the example. Git ignores everything in "private"."""
    own = folder / "private" / "persona.md"
    return (own if own.exists() else folder / "persona.example.md").read_text(encoding="utf8")


def be_the_only_copy(folder: Path) -> sqlite3.Connection:
    """Ends the program if another copy is running. The lock lasts as long as the returned connection.

    A second copy would take a reply that the first one is sending for the leftover of a crash.
    """
    folder.mkdir(parents=True, exist_ok=True)
    # An empty database, used only for its lock. Every system releases it when the program ends.
    lock = sqlite3.connect(folder / "running.sqlite3", timeout=0)
    try:
        lock.execute("BEGIN EXCLUSIVE")
    except sqlite3.OperationalError:
        lock.close()
        sys.exit("comment-agent is already running.")
    return lock


def choose_platform(*, use_youtube: bool, use_claude: bool) -> tuple[Platform, Path]:
    """The platform, and the database that belongs to it."""
    if not use_youtube:
        return FakePlatform(SAMPLE_COMMENTS), CLAUDE_DATABASE if use_claude else DATABASE
    # Loaded only when needed, like Claude below.
    from comment_agent.youtube import YouTube
    from comment_agent.youtube_login import sign_in

    try:
        youtube = YouTube(sign_in(PRIVATE))
    except NotAvailable as problem:
        sys.exit(str(problem))
    except OSError as problem:
        # Every problem with the connection is an OSError too.
        sys.exit(f"YouTube cannot be reached: {type(problem).__name__}")
    # One file per channel. Otherwise an unclear reply of one channel would be looked for as another one.
    return youtube, PROJECT / "data" / f"youtube-{youtube.channel_id}.sqlite3"


def choose_drafter(*, use_claude: bool, use_youtube: bool) -> Drafter | None:
    if use_youtube and not use_claude:
        return None  # The prepared answers fit only the sample comments.
    if not use_claude:
        return FakeDrafter(Draft(Kind.SKIP), SAMPLE_DRAFTS)
    # Loaded only when needed, because the package takes a while.
    from anthropic import Anthropic

    from comment_agent.haiku_drafter import HaikuDrafter

    client = Anthropic()
    if not (client.api_key or client.auth_token or client.credentials):
        sys.exit('No login for Claude found. Run "ant auth login" or set ANTHROPIC_API_KEY first.')
    return HaikuDrafter(client)


def keep_working(desk: Desk) -> None:
    while True:
        try:
            desk.do_what_is_due()
        except Exception as problem:
            # Without this, one locked database would end the regular work until the next start.
            log.warning("The regular work failed: %s", type(problem).__name__)
        time.sleep(30)


def start_background_work(desk: Desk) -> None:
    """Runs beside the page, so that the page is there while the first drafts are being written."""
    # Daemon threads end together with the program.
    Thread(target=keep_working, args=(desk,), daemon=True).start()
    Thread(target=desk.refresh, daemon=True).start()


def something_uses_our_port() -> bool:
    with socket.socket() as connection:
        connection.settimeout(1)
        return connection.connect_ex((HOST, PORT)) == 0


def main() -> None:
    options = argparse.ArgumentParser(prog="comment-agent")
    options.add_argument("--claude", action="store_true", help="real drafts from Claude, which cost money")
    options.add_argument("--youtube", action="store_true", help="the real comments of your YouTube channel")
    chosen = options.parse_args()
    use_claude: bool = chosen.claude
    use_youtube: bool = chosen.youtube
    logging.basicConfig(format="%(asctime)s %(message)s")
    logging.getLogger("comment_agent").setLevel(logging.INFO)
    # Before the sign-in, which can take minutes. The name keeps the lock until the program ends.
    _lock = be_the_only_copy(PROJECT / "data")
    if something_uses_our_port():
        sys.exit(f"Port {PORT} is in use by another program.")
    drafter = choose_drafter(use_claude=use_claude, use_youtube=use_youtube)
    platform, database = choose_platform(use_youtube=use_youtube, use_claude=use_claude)
    desk = Desk(platform, drafter, read_persona(PROJECT), Store(database))
    start_background_work(desk)
    create_app(desk).run(host=HOST, port=PORT)


if __name__ == "__main__":
    main()
