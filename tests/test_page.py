"""Uses the program the way the owner does: open the page, click, see what reached the platform."""

import re
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from pathlib import Path
from threading import Barrier

import pytest

from comment_agent.desk import Desk
from comment_agent.fake_drafter import FakeDrafter
from comment_agent.fake_platform import FakePlatform
from comment_agent.reply_check import CheckedReply
from comment_agent.store import Store
from comment_agent.web import create_app


class Visit:
    """One start of the program, with a browser in front and a fake platform behind."""

    def __init__(self, store: Store, draft: str = "Thank you!", platform: FakePlatform | None = None) -> None:
        self.platform = platform or FakePlatform()
        self._browser = create_app(Desk(self.platform, FakeDrafter(draft), store)).test_client()
        self.page = ""
        self.open()

    def open(self) -> None:
        self.page = self._browser.get("/").text

    def click_send(self, typed: str | None = None) -> None:
        """Sends the form on the page as it is, or with the text the owner typed instead."""
        [address] = re.findall(r'<form method="post" action="([^"]+)"', self.page)
        text = self.reply_box() if typed is None else typed
        self._post(address, {"text": text})

    def click_dismiss(self) -> None:
        [address] = re.findall(r'formaction="([^"]+)"', self.page)
        self._post(address, {})

    def _post(self, address: str, form: dict[str, str]) -> None:
        self.page = self._browser.post(
            address, data=form, headers={"Origin": "http://localhost"}, follow_redirects=True
        ).text

    def reply_box(self) -> str:
        [text] = re.findall(r"<textarea[^>]*>(.*?)</textarea>", self.page, re.DOTALL)
        return unescape(text)


def test_page_shows_the_comment_the_video_title_and_the_draft(store: Store) -> None:
    visit = Visit(store, draft="Glad it helped!")

    assert "How long did this take you?" in visit.page
    assert "Building a bookshelf in one day" in visit.page
    assert visit.reply_box() == "Glad it helped!"


def test_one_click_sends_the_draft_once(store: Store) -> None:
    visit = Visit(store, draft="Glad it helped!")

    visit.click_send()

    assert visit.platform.received == [("sample-1", "Glad it helped!")]
    assert "How long did this take you?" not in visit.page


def test_the_text_the_owner_typed_is_sent_instead_of_the_draft(store: Store) -> None:
    visit = Visit(store, draft="Glad it helped!")

    visit.click_send(typed="About nine hours.")

    assert visit.platform.received == [("sample-1", "About nine hours.")]


def test_a_second_click_sends_nothing_more(store: Store) -> None:
    visit = Visit(store)
    page_before_sending = visit.page
    visit.click_send()

    visit.page = page_before_sending
    visit.click_send()

    assert len(visit.platform.received) == 1
    assert "Not sent: this comment already has your reply." in visit.page


def test_a_link_from_the_model_never_reaches_the_platform(store: Store) -> None:
    visit = Visit(store, draft="More on https://example.com")

    visit.click_send()

    assert visit.platform.received == []
    assert "Not sent: no links" in visit.page


def test_a_link_from_the_owner_never_reaches_the_platform_and_can_be_corrected(store: Store) -> None:
    visit = Visit(store)

    visit.click_send(typed="Plans are on www.example.com")

    assert visit.platform.received == []
    assert "Not sent: no links" in visit.page
    assert visit.reply_box() == "Plans are on www.example.com"

    visit.click_send(typed="Plans are coming soon.")

    assert visit.platform.received == [("sample-1", "Plans are coming soon.")]


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("More on example dot com", "no links"),
        ("Thanks @someone", "no @names"),
        ("Call 555-0100-199", "no phone numbers"),
        ("Thank\N{ZERO WIDTH SPACE} you", "no hidden characters"),
        ("Thank\r\nyou", "only one line"),
        ("a" * 201, "at most 200 characters"),
        ("", "not empty"),
    ],
)
def test_no_broken_rule_reaches_the_platform(store: Store, text: str, reason: str) -> None:
    visit = Visit(store)

    visit.click_send(typed=text)

    assert visit.platform.received == []
    assert f"Not sent: {reason}." in visit.page


def test_a_sent_comment_does_not_come_back_after_a_restart(store: Store) -> None:
    Visit(store).click_send()

    after_restart = Visit(store)

    assert "Nothing is waiting for you" in after_restart.page


def test_a_dismissed_comment_does_not_come_back_and_nothing_is_sent(store: Store) -> None:
    visit = Visit(store)

    visit.click_dismiss()

    assert "Comment dismissed." in visit.page
    assert "Nothing is waiting for you" in visit.page
    assert visit.platform.received == []
    assert "Nothing is waiting for you" in Visit(store).page


def test_an_old_page_cannot_send_to_a_dismissed_comment_or_dismiss_a_sent_one(store: Store) -> None:
    visit = Visit(store)
    old_page = visit.page
    visit.click_dismiss()

    visit.page = old_page
    visit.click_send()
    assert "Not sent: you have dismissed this comment." in visit.page

    visit.page = old_page
    visit.click_dismiss()
    assert "Not dismissed: you have dismissed this comment." in visit.page
    assert visit.platform.received == []


def test_two_sends_at_the_same_moment_lead_to_one_reply(store: Store) -> None:
    both_have_looked = Barrier(2, timeout=5)

    class SlowPlatform(FakePlatform):
        def has_answered(self, comment_id: str) -> bool:
            answered = super().has_answered(comment_id)
            both_have_looked.wait()
            return answered

    # Two running copies of the program with the same database, which is harder than two clicks in one.
    platform = SlowPlatform()
    visits = [Visit(store, platform=platform), Visit(store, platform=platform)]

    with ThreadPoolExecutor() as threads:
        list(threads.map(Visit.click_send, visits))

    assert len(platform.received) == 1
    assert sorted("Reply sent." in visit.page for visit in visits) == [False, True]


def test_a_comment_answered_elsewhere_is_not_answered_again(store: Store) -> None:
    visit = Visit(store)
    visit.platform.answered_elsewhere.add("sample-1")

    visit.click_send()

    assert visit.platform.received == []
    assert "Not sent: the channel has already answered this comment." in visit.page
    assert "Nothing is waiting for you" in Visit(store).page


def test_a_clear_no_from_the_platform_opens_the_comment_again(store: Store) -> None:
    visit = Visit(store)
    visit.platform.refuses_because = "comments are turned off"

    visit.click_send(typed="About nine hours.")

    assert "Not sent: comments are turned off." in visit.page
    assert visit.reply_box() == "About nine hours."

    visit.platform.refuses_because = None
    visit.click_send()

    assert visit.platform.received == [("sample-1", "About nine hours.")]


def test_a_reply_without_a_clear_answer_is_never_sent_again(store: Store) -> None:
    class SilentPlatform(FakePlatform):
        def reply(self, comment_id: str, reply: CheckedReply) -> None:
            super().reply(comment_id, reply)
            raise TimeoutError

        def has_answered(self, comment_id: str) -> bool:
            return False  # A new reply may take a while to show up.

    visit = Visit(store, platform=SilentPlatform())
    old_page = visit.page
    visit.click_send()

    visit.page = old_page
    visit.click_send()

    assert len(visit.platform.received) == 1
    assert "Not sent: a reply was started and may have arrived." in visit.page
    assert "Nothing is waiting for you" in Visit(store).page


def test_the_database_contains_no_names_and_no_texts(store: Store, tmp_path: Path) -> None:
    Visit(store, draft="Glad it helped!").click_send()

    [file] = tmp_path.iterdir()
    content = file.read_bytes()

    assert b"sample-1" in content
    for private in (b"Sample Viewer", b"How long", b"bookshelf", b"Glad it helped"):
        assert private not in content
