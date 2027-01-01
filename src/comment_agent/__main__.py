"""Starts the program. The only place that knows which platform and which model are used."""

import argparse
import logging
import socket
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
from comment_agent.web import create_app

log = logging.getLogger(__name__)

# In the project folder, wherever the program is started from. Git ignores everything in "data".
# Delete the file to get the sample comments back.
PROJECT = Path(__file__).parents[2]
DATABASE = PROJECT / "data" / "sample.sqlite3"
# Its own file. Otherwise the kept drafts of the fake model would take the place of the real ones.
CLAUDE_DATABASE = PROJECT / "data" / "sample-claude.sqlite3"
# 127.0.0.1 means: reachable from this computer only.
HOST = "127.0.0.1"
PORT = 5000


def read_persona(folder: Path) -> str:
    """The owner's own persona, or the example. Git ignores everything in "private"."""
    own = folder / "private" / "persona.md"
    return (own if own.exists() else folder / "persona.example.md").read_text(encoding="utf8")


def choose_drafter(*, use_claude: bool) -> Drafter:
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
    use_claude: bool = options.parse_args().claude
    logging.basicConfig(format="%(asctime)s %(message)s")
    logging.getLogger("comment_agent").setLevel(logging.INFO)
    # A second copy would take a reply that the first one is sending for the leftover of a crash.
    if something_uses_our_port():
        sys.exit(f"Port {PORT} is in use. Is comment-agent already running?")
    drafter = choose_drafter(use_claude=use_claude)
    store = Store(CLAUDE_DATABASE if use_claude else DATABASE)
    desk = Desk(FakePlatform(SAMPLE_COMMENTS), drafter, read_persona(PROJECT), store)
    start_background_work(desk)
    create_app(desk).run(host=HOST, port=PORT)


if __name__ == "__main__":
    main()
