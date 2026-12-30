"""A platform with one invented comment. It needs no account and posts nothing anywhere."""

from comment_agent.reply_check import CheckedReply
from comment_agent.video_platform import Comment


class FakePlatform:
    def __init__(self) -> None:
        self.received: list[tuple[str, str]] = []

    def open_comments(self) -> list[Comment]:
        return [
            Comment(
                id="sample-1",
                author="Sample Viewer",
                text="How long did this take you?",
                video_title="Building a bookshelf in one day",
            )
        ]

    def reply(self, comment_id: str, reply: CheckedReply) -> None:
        self.received.append((comment_id, reply.text))
