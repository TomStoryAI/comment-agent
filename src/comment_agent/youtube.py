"""YouTube, through its official API: https://developers.google.com/youtube/v3/docs"""

from collections.abc import Iterable, Iterator, Sequence
from http import HTTPStatus
from itertools import batched
from typing import Literal
from urllib.parse import urlencode

from google.auth.exceptions import GoogleAuthError, RefreshError
from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel
from requests import Response, Session

from comment_agent.reply_check import CheckedReply
from comment_agent.video_platform import Comment, NotAccepted, NotAvailable

API = "https://youtube.googleapis.com/youtube/v3/"
SECONDS_TO_WAIT = 30
MOST_PER_PAGE = 100
MOST_VIDEOS_PER_REQUEST = 50

# YouTube's reasons for a clear no: nothing was posted. Everything else may have been posted after all, also
# "processingFailure", which YouTube itself calls a possible passing problem.
# From https://developers.google.com/youtube/v3/docs/errors on 2027-01-01.
CLEAR_NO = {
    "commentTextRequired": "YouTube says the reply is empty",
    "commentTextTooLong": "YouTube says the reply is too long",
    "operationNotSupported": "YouTube does not allow a reply to this comment",
    "parentCommentNotFound": "this comment is no longer on YouTube",
    "forbidden": "YouTube does not allow this account to reply here",
    "quotaExceeded": "Google's daily limit for this program is used up",
    "rateLimitExceeded": "YouTube wants us to wait a little",
}

type Resource = Literal["channels", "commentThreads", "comments", "videos"]


class _Part(BaseModel):
    """A part of YouTube's answer. Names only what we need, anything else is ignored."""

    # Comments must not end up in an error message either.
    model_config = ConfigDict(alias_generator=to_camel, hide_input_in_errors=True)


class _ChannelId(_Part):
    value: str


class _CommentDetails(_Part):
    text_display: str
    author_display_name: str = ""
    # Missing if YouTube does not know the channel of the author.
    author_channel_id: _ChannelId | None = None


class _Comment(_Part):
    id: str
    snippet: _CommentDetails

    def is_from(self, channel_id: str) -> bool:
        author = self.snippet.author_channel_id
        return author is not None and author.value == channel_id


class _Posted(_Part):
    id: str


class _Replies(_Part):
    comments: list[_Comment] = []


class _ThreadDetails(_Part):
    video_id: str = ""
    top_level_comment: _Comment
    total_reply_count: int


class _Thread(_Part):
    snippet: _ThreadDetails
    # Only some of the replies. YouTube promises no more than that.
    replies: _Replies = _Replies()


class _Titled(_Part):
    title: str


class _ChannelOrVideo(_Part):
    id: str
    snippet: _Titled


class _Page[Item](_Part):
    items: list[Item] = []
    next_page_token: str | None = None


class _Error(_Part):
    reason: str = ""


class _Errors(_Part):
    errors: list[_Error] = []


class _Problem(_Part):
    error: _Errors


class _NotFound(Exception):
    """YouTube does not know what we asked for, or no longer does."""


class YouTube:
    """The comments of the channel the owner has signed in with."""

    def __init__(self, session: Session) -> None:
        self._session = session
        channels = list(self._all("channels", _Page[_ChannelOrVideo], part="snippet", mine="true"))
        if not channels:
            raise NotAvailable(
                "This Google account has no YouTube channel."
                " Delete private/youtube-token.json to choose another one."
            )
        self.channel_id = channels[0].id
        self.channel_name = channels[0].snippet.title

    def open_comments(self) -> Sequence[Comment]:
        threads = [
            thread.snippet
            for thread in self._all(
                "commentThreads",
                _Page[_Thread],
                part="snippet,replies",
                allThreadsRelatedToChannelId=self.channel_id,
                textFormat="plainText",
                maxResults=str(MOST_PER_PAGE),
            )
            if self._is_open(thread)
        ]
        titles = self._video_titles({thread.video_id for thread in threads if thread.video_id})
        return [
            Comment(
                id=thread.top_level_comment.id,
                author=thread.top_level_comment.snippet.author_display_name,
                text=thread.top_level_comment.snippet.text_display,
                video_title=titles.get(thread.video_id, "Unknown video"),
                link=_link(thread.video_id, thread.top_level_comment.id) if thread.video_id else "",
            )
            for thread in threads
        ]

    def has_answered(self, comment_id: str) -> bool:
        try:
            return self._has_answered(comment_id)
        except _NotFound as problem:
            raise NotAvailable("This comment is no longer on YouTube.") from problem

    def _has_answered(self, comment_id: str) -> bool:
        replies = self._all(
            "comments",
            _Page[_Comment],
            part="snippet",
            parentId=comment_id,
            textFormat="plainText",
            maxResults=str(MOST_PER_PAGE),
        )
        return any(reply.is_from(self.channel_id) for reply in replies)

    def reply(self, comment_id: str, reply: CheckedReply) -> None:
        # Posted once. Only if YouTube refuses the login does the package renew it and ask again.
        try:
            response = self._session.post(
                API + "comments",
                params={"part": "snippet"},
                json={"snippet": {"parentId": comment_id, "textOriginal": reply.text}},
                timeout=SECONDS_TO_WAIT,
                # Following one could post a second time.
                allow_redirects=False,
            )
        except GoogleAuthError as problem:
            # The login comes first, so the reply was not sent.
            raise NotAccepted("the login for YouTube did not work") from problem
        if response.status_code == HTTPStatus.UNAUTHORIZED:
            raise NotAccepted("the login for YouTube did not work")
        if clear_no := _reasons(response) & CLEAR_NO.keys():
            raise NotAccepted(", ".join(CLEAR_NO[reason] for reason in sorted(clear_no)))
        response.raise_for_status()
        # Only the finished comment proves that it was posted. Anything else raises an error here.
        _Posted.model_validate_json(response.content)

    def _is_open(self, thread: _Thread) -> bool:
        comment, delivered = thread.snippet.top_level_comment, thread.replies.comments
        if comment.is_from(self.channel_id) or any(reply.is_from(self.channel_id) for reply in delivered):
            return False
        if thread.snippet.total_reply_count > len(delivered):
            try:
                return not self._has_answered(comment.id)
            except _NotFound:
                return False  # Deleted a moment ago. The other comments are not affected.
        return True

    def _video_titles(self, video_ids: Iterable[str]) -> dict[str, str]:
        return {
            video.id: video.snippet.title
            for some in batched(video_ids, MOST_VIDEOS_PER_REQUEST, strict=False)
            for video in self._all("videos", _Page[_ChannelOrVideo], part="snippet", id=",".join(some))
        }

    def _all[Item](self, resource: Resource, shape: type[_Page[Item]], **asked: str) -> Iterator[Item]:
        """Reads one page after the other."""
        while True:
            page = shape.model_validate_json(self._get(resource, asked).content)
            yield from page.items
            if not page.next_page_token:
                return
            asked["pageToken"] = page.next_page_token

    def _get(self, resource: Resource, asked: dict[str, str]) -> Response:
        try:
            response = self._session.get(API + resource, params=asked, timeout=SECONDS_TO_WAIT)
        except RefreshError as problem:
            raise _login_has_ended() from problem
        if response.status_code == HTTPStatus.UNAUTHORIZED:
            raise _login_has_ended()
        if "quotaExceeded" in _reasons(response):
            raise NotAvailable("Google's daily limit for this program is used up. It starts anew every day.")
        if response.status_code == HTTPStatus.NOT_FOUND:
            raise _NotFound
        if response.status_code == HTTPStatus.FORBIDDEN:
            # For example if the owner has not enabled the API in the project yet.
            reasons = ", ".join(sorted(_reasons(response))) or "no reason given"
            raise NotAvailable(f"YouTube refused ({reasons}). See docs/youtube-setup.md.")
        response.raise_for_status()
        return response


def _link(video_id: str, comment_id: str) -> str:
    # With "lc", YouTube shows this comment first.
    return "https://www.youtube.com/watch?" + urlencode({"v": video_id, "lc": comment_id})


def _login_has_ended() -> NotAvailable:
    return NotAvailable("The login for YouTube has ended. Restart the program to sign in again.")


def _reasons(response: Response) -> set[str]:
    """Why YouTube refused, in its own short words. Empty if it did not refuse."""
    if response.ok:
        return set()
    try:
        problem = _Problem.model_validate_json(response.content)
    except ValueError:
        return set()
    return {error.reason for error in problem.error.errors}
