"""A platform with invented comments. It needs no account and posts nothing anywhere."""

from collections.abc import Sequence

from comment_agent.reply_check import CheckedReply
from comment_agent.video_platform import Comment

SAMPLE_COMMENTS = (
    Comment(
        id="sample-1",
        author="Sample Viewer",
        text="How long did this take you?",
        video_title="Building a bookshelf in one day",
    ),
)


class FakePlatform:
    def __init__(self, comments: Sequence[Comment] = SAMPLE_COMMENTS) -> None:
        self._comments = comments
        self.received: list[tuple[str, str]] = []

    def open_comments(self) -> Sequence[Comment]:
        return self._comments

    def reply(self, comment_id: str, reply: CheckedReply) -> None:
        self.received.append((comment_id, reply.text))
