"""The real YouTube part against an invented YouTube in the documented shape. Nothing leaves this computer."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, override
from urllib.parse import parse_qs, urlsplit

import pytest
from google.auth.exceptions import RefreshError
from requests import ConnectionError, PreparedRequest, ReadTimeout, Response, Session
from requests.adapters import BaseAdapter

from comment_agent.desk import Desk, MayHaveArrived
from comment_agent.store import Store
from comment_agent.video_platform import Comment, NotAvailable
from comment_agent.web import create_app
from comment_agent.youtube import YouTube

ME = "channel-of-the-owner"
VIEWER = "channel-of-a-viewer"


def comment(comment_id: str, author: str | None = VIEWER, text: str = "Nice!") -> dict[str, Any]:
    snippet: dict[str, Any] = {"textDisplay": text, "authorDisplayName": "@invented-viewer"}
    if author is not None:
        snippet["authorChannelId"] = {"value": author}
    return {"kind": "youtube#comment", "id": comment_id, "snippet": snippet}


class InventedYouTube(BaseAdapter):
    """Stands in for YouTube's server and remembers what it was asked."""

    def __init__(self) -> None:
        super().__init__()
        self.channels: list[dict[str, Any]] = [{"id": ME, "snippet": {"title": "Invented Channel"}}]
        self.threads: list[dict[str, Any]] = []
        self.replies: dict[str, list[dict[str, Any]]] = {}
        self.titles = {"video-1": "Building a bookshelf in one day"}
        self.page_size = 100
        self.replies_in_a_thread = 5
        self.requests: list[PreparedRequest] = []
        self.fails_with: Exception | tuple[int, str] | None = None
        self.posted: list[tuple[str, str]] = []
        # Only for sending, while reading still works.
        self.refuses_with: Exception | tuple[int, str] | None = None
        self.posts_anyway = False

    def add(self, top: dict[str, Any], *replies: dict[str, Any], video: str = "video-1") -> None:
        top["snippet"]["videoId"] = video
        self.replies[top["id"]] = list(replies)
        thread: dict[str, Any] = {
            "id": top["id"],
            "snippet": {"videoId": video, "topLevelComment": top, "totalReplyCount": len(replies)},
        }
        # YouTube leaves "replies" out if there are none, and delivers only some of them if there are many.
        if replies:
            thread["replies"] = {"comments": list(replies[: self.replies_in_a_thread])}
        self.threads.append(thread)

    @override
    def send(self, request: PreparedRequest, *args: Any, **options: Any) -> Response:
        self.requests.append(request)
        if isinstance(self.fails_with, Exception):
            raise self.fails_with
        if self.fails_with is not None:
            status, reason = self.fails_with
            return answer(request, {"error": {"code": status, "errors": [{"reason": reason}]}}, status)
        address = urlsplit(request.url or "")
        assert address.netloc == "youtube.googleapis.com"
        asked = {name: values[0] for name, values in parse_qs(address.query).items()}
        match request.method, address.path.removeprefix("/youtube/v3/"):
            case "POST", "comments":
                return self._receive(request, asked)
            case "GET", "channels":
                assert asked["mine"] == "true"
                return answer(request, {"items": self.channels} if self.channels else {})
            case "GET", "commentThreads":
                assert asked["allThreadsRelatedToChannelId"] == ME
                return answer(request, self._page(self.threads, asked))
            case "GET", "comments" if asked["parentId"] not in self.replies:
                return answer(
                    request, {"error": {"code": 404, "errors": [{"reason": "commentNotFound"}]}}, 404
                )
            case "GET", "comments":
                return answer(request, self._page(self.replies[asked["parentId"]], asked))
            case "GET", "videos":
                ids = asked["id"].split(",")
                assert len(ids) <= 50
                found = [{"id": i, "snippet": {"title": self.titles[i]}} for i in ids if i in self.titles]
                return answer(request, {"items": found})
            case other:
                raise AssertionError(other)

    def _receive(self, request: PreparedRequest, asked: dict[str, str]) -> Response:
        assert asked == {"part": "snippet"}
        sent = json.loads(request.body or "")["snippet"]
        assert sent.keys() == {"parentId", "textOriginal"}
        if isinstance(self.refuses_with, tuple):
            status, reason = self.refuses_with
            return answer(request, {"error": {"code": status, "errors": [{"reason": reason}]}}, status)
        if self.refuses_with is None or self.posts_anyway:
            self.posted.append((sent["parentId"], sent["textOriginal"]))
            self.replies[sent["parentId"]].append(comment("new", author=ME, text=sent["textOriginal"]))
        if self.refuses_with is not None:
            raise self.refuses_with
        return answer(request, comment("new", author=ME, text=sent["textOriginal"]))

    def _page(self, items: list[dict[str, Any]], asked: dict[str, str]) -> dict[str, Any]:
        # Without "plainText", YouTube delivers HTML.
        assert asked["textFormat"] == "plainText"
        start = int(asked.get("pageToken", 0))
        page: dict[str, Any] = {"items": items[start : start + self.page_size]}
        if start + self.page_size < len(items):
            page["nextPageToken"] = str(start + self.page_size)
        return page

    @override
    def close(self) -> None: ...


def answer(request: PreparedRequest, content: dict[str, Any], status: int = 200) -> Response:
    response = Response()
    response.status_code = status
    response.url = request.url or ""
    if status == 307:
        # Asks the browser to send the same again.
        response.headers["Location"] = response.url
    response._content = json.dumps(content).encode()  # pyright: ignore[reportPrivateUsage]
    return response


@pytest.fixture
def server() -> InventedYouTube:
    return InventedYouTube()


@pytest.fixture
def session(server: InventedYouTube) -> Session:
    session = Session()
    session.mount("https://", server)
    return session


@pytest.fixture
def youtube(session: Session) -> YouTube:
    return YouTube(session)


def ids(youtube: YouTube) -> list[str]:
    return [item.id for item in youtube.open_comments()]


def test_an_open_comment_comes_with_its_author_and_video_title(
    server: InventedYouTube, youtube: YouTube
) -> None:
    server.add(comment("c1", text="How long did this take you? <3"))

    assert youtube.open_comments() == [
        Comment(
            "c1",
            "@invented-viewer",
            "How long did this take you? <3",
            "Building a bookshelf in one day",
            "https://www.youtube.com/watch?v=video-1&lc=c1",
        )
    ]


def test_a_comment_from_the_channel_itself_is_not_open(server: InventedYouTube, youtube: YouTube) -> None:
    server.add(comment("c1", author=ME))

    assert ids(youtube) == []


def test_only_an_answer_from_the_channel_closes_a_comment(server: InventedYouTube, youtube: YouTube) -> None:
    server.add(comment("c1"), comment("c1.r1"), comment("c1.r2", author=ME))
    server.add(comment("c2"), comment("c2.r1"))

    assert ids(youtube) == ["c2"]


def test_an_answer_youtube_does_not_deliver_at_once_is_found(
    server: InventedYouTube, youtube: YouTube
) -> None:
    server.page_size = 4
    others = [comment(f"c1.r{number}") for number in range(9)]
    server.add(comment("c1"), *others, comment("c1.mine", author=ME))

    assert ids(youtube) == []


def test_the_replies_are_only_asked_for_when_some_are_missing(
    server: InventedYouTube, youtube: YouTube
) -> None:
    server.add(comment("c1"), comment("c1.r1"))

    youtube.open_comments()

    assert not [request for request in server.requests if "parentId" in (request.url or "")]


def test_all_pages_are_read(server: InventedYouTube, youtube: YouTube) -> None:
    server.page_size = 2
    for number in range(5):
        server.add(comment(f"c{number}"))

    assert ids(youtube) == ["c0", "c1", "c2", "c3", "c4"]


def test_more_than_50_videos_get_their_titles(server: InventedYouTube, youtube: YouTube) -> None:
    server.titles = {f"video-{number}": f"Title {number}" for number in range(60)}
    for number in range(60):
        server.add(comment(f"c{number}"), video=f"video-{number}")

    titles = [item.video_title for item in youtube.open_comments()]
    assert titles == [f"Title {number}" for number in range(60)]


def test_a_missing_title_or_author_does_not_hide_a_comment(server: InventedYouTube, youtube: YouTube) -> None:
    server.add(comment("c1", author=None), video="video-nobody-may-see")

    [item] = youtube.open_comments()

    assert item.video_title == "Unknown video"


def test_has_answered_looks_at_all_replies(server: InventedYouTube, youtube: YouTube) -> None:
    server.page_size = 1
    server.add(comment("c1"), comment("c1.r1"), comment("c1.r2", author=ME))
    server.add(comment("c2"), comment("c2.r1"))

    assert youtube.has_answered("c1")
    assert not youtube.has_answered("c2")


def test_a_comment_that_was_just_deleted_does_not_hide_the_others(
    server: InventedYouTube, youtube: YouTube
) -> None:
    server.replies_in_a_thread = 0
    server.add(comment("c1"), comment("c1.r1"))
    server.add(comment("c2"))
    del server.replies["c1"]

    assert ids(youtube) == ["c2"]
    with pytest.raises(NotAvailable, match="no longer on YouTube"):
        youtube.has_answered("c1")


def test_an_account_without_a_channel_is_refused(server: InventedYouTube, session: Session) -> None:
    server.channels = []

    with pytest.raises(NotAvailable, match="has no YouTube channel"):
        YouTube(session)


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (RefreshError("invalid_grant"), "Restart the program to sign in again"),
        ((401, "authError"), "Restart the program to sign in again"),
        ((403, "quotaExceeded"), "daily limit"),
        ((403, "accessNotConfigured"), "YouTube refused (accessNotConfigured). See docs/youtube-setup.md."),
    ],
)
def test_the_page_says_what_is_wrong_and_what_to_do(
    server: InventedYouTube,
    youtube: YouTube,
    store: Store,
    failure: Exception | tuple[int, str],
    message: str,
) -> None:
    server.fails_with = failure
    desk = Desk(youtube, None, "", store)
    desk.refresh()

    page = create_app(desk).test_client().get("/").text

    assert "could not be collected" in page
    assert message in page


class Clock:
    now = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def desk(server: InventedYouTube, youtube: YouTube, store: Store, clock: Clock) -> Desk:
    """The whole way to send, with one open comment."""
    server.add(comment("c1"))
    desk = Desk(youtube, None, "", store, clock)
    desk.refresh()
    return desk


def open_ids(desk: Desk) -> list[str]:
    return [item.comment.id for item in desk.waiting()]


def test_one_send_posts_one_reply_under_the_comment(server: InventedYouTube, desk: Desk) -> None:
    assert desk.send("c1", "Thank you! 🪚") is None
    assert desk.send("c1", "Thank you! 🪚") == "this comment already has your reply"

    assert server.posted == [("c1", "Thank you! 🪚")]


def test_right_before_posting_the_program_looks_for_an_answer(server: InventedYouTube, desk: Desk) -> None:
    server.replies["c1"].append(comment("c1.mine", author=ME))

    assert desk.send("c1", "Thank you!") == "the channel has already answered this comment"

    assert server.posted == []


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        ((400, "operationNotSupported"), "YouTube does not allow a reply to this comment"),
        ((403, "forbidden"), "YouTube does not allow this account to reply here"),
        ((403, "quotaExceeded"), "Google's daily limit for this program is used up"),
        ((404, "parentCommentNotFound"), "this comment is no longer on YouTube"),
        ((401, "authError"), "the login for YouTube did not work"),
        (RefreshError("invalid_grant"), "the login for YouTube did not work"),
    ],
)
def test_a_clear_no_gives_the_reason_and_opens_the_comment_again(
    server: InventedYouTube, desk: Desk, failure: Exception | tuple[int, str], reason: str
) -> None:
    server.refuses_with = failure

    assert desk.send("c1", "Thank you!") == reason

    assert open_ids(desk) == ["c1"]


@pytest.mark.parametrize(
    "failure",
    [
        ReadTimeout(),
        ConnectionError(),
        (503, "backendError"),
        (500, "internalError"),
        (400, "processingFailure"),
        (400, "aReasonNobodyKnowsYet"),
        (307, "redirect"),
        (200, "notAComment"),
    ],
)
def test_without_a_clear_answer_the_comment_is_locked_and_nothing_is_sent_twice(
    server: InventedYouTube, desk: Desk, failure: Exception | tuple[int, str]
) -> None:
    server.refuses_with = failure

    with pytest.raises(MayHaveArrived):
        desk.send("c1", "Thank you!")

    assert open_ids(desk) == []
    assert [request.method for request in server.requests].count("POST") == 1


@pytest.mark.parametrize("arrived", [True, False])
def test_the_look_after_20_minutes_finds_out_whether_the_reply_arrived(
    server: InventedYouTube, desk: Desk, clock: Clock, arrived: bool
) -> None:
    server.refuses_with = ReadTimeout()
    server.posts_anyway = arrived
    with pytest.raises(MayHaveArrived):
        desk.send("c1", "Thank you!")

    clock.now += timedelta(minutes=20)
    desk.do_what_is_due()

    # Not found means: still locked, and the owner has to look.
    assert [(item.comment_id, item.look_at) for item in desk.locked()] == ([] if arrived else [("c1", None)])
    assert [request.method for request in server.requests].count("POST") == 1


def test_an_ended_login_is_named_when_the_owner_clicks_send(server: InventedYouTube, desk: Desk) -> None:
    server.fails_with = RefreshError("invalid_grant")

    problem = desk.send("c1", "Thank you!")

    assert problem == "The login for YouTube has ended. Restart the program to sign in again"
    assert server.posted == []


def test_without_a_model_the_owner_writes_the_replies(
    server: InventedYouTube, youtube: YouTube, store: Store
) -> None:
    server.add(comment("c1"))
    desk = Desk(youtube, None, "", store)
    desk.refresh()

    page = create_app(desk).test_client().get("/").text

    assert "Nice!" in page
    assert "For you to write (1)" in page
    assert "no draft yet" not in page
    assert "Invented Channel" in page


def test_no_text_or_name_reaches_the_database(
    server: InventedYouTube, youtube: YouTube, store: Store, tmp_path: Path
) -> None:
    server.add(comment("c1", text="A very personal question"))
    desk = Desk(youtube, None, "", store)
    desk.refresh()
    desk.dismiss("c1")

    stored = (tmp_path / "comments.sqlite3").read_bytes()
    assert b"c1" in stored
    assert b"personal" not in stored
    assert b"invented-viewer" not in stored
