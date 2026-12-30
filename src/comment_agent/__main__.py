"""Starts the program. The only place that knows which platform and which model are used."""

from comment_agent.desk import Desk
from comment_agent.fake_drafter import FakeDrafter
from comment_agent.fake_platform import FakePlatform
from comment_agent.web import create_app


def main() -> None:
    desk = Desk(FakePlatform(), FakeDrafter("Thank you! It took me about nine hours."))
    # 127.0.0.1 means: reachable from this computer only.
    create_app(desk).run(host="127.0.0.1", port=5000)


if __name__ == "__main__":
    main()
