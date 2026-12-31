"""Starts the program. The only place that knows which platform and which model are used."""

from pathlib import Path

from comment_agent.desk import Desk
from comment_agent.fake_drafter import FakeDrafter
from comment_agent.fake_platform import FakePlatform
from comment_agent.store import Store
from comment_agent.web import create_app

# In the project folder, wherever the program is started from. Git ignores everything in "data".
# Delete the file to get the sample comment back.
DATABASE = Path(__file__).parents[2] / "data" / "sample.sqlite3"


def main() -> None:
    desk = Desk(FakePlatform(), FakeDrafter("Thank you! It took me about nine hours."), Store(DATABASE))
    # 127.0.0.1 means: reachable from this computer only.
    create_app(desk).run(host="127.0.0.1", port=5000)


if __name__ == "__main__":
    main()
