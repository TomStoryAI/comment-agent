"""Uses the program the way the owner does: open the page, click, see what reached the platform."""

import re
from html import unescape

import pytest

from comment_agent.desk import Desk
from comment_agent.fake_drafter import FakeDrafter
from comment_agent.fake_platform import FakePlatform
from comment_agent.web import create_app


class Visit:
    """One start of the program, with a browser in front and a fake platform behind."""

    def __init__(self, draft: str = "Thank you!") -> None:
        self.platform = FakePlatform()
        self._browser = create_app(Desk(self.platform, FakeDrafter(draft))).test_client()
        self.page = ""
        self.open()

    def open(self) -> None:
        self.page = self._browser.get("/").text

    def click_send(self, typed: str | None = None) -> None:
        """Sends the form on the page as it is, or with the text the owner typed instead."""
        [address] = re.findall(r'<form method="post" action="([^"]+)"', self.page)
        text = self.reply_box() if typed is None else typed
        self.page = self._browser.post(
            address, data={"text": text}, headers={"Origin": "http://localhost"}, follow_redirects=True
        ).text

    def reply_box(self) -> str:
        [text] = re.findall(r"<textarea[^>]*>(.*?)</textarea>", self.page, re.DOTALL)
        return unescape(text)


def test_page_shows_the_comment_the_video_title_and_the_draft() -> None:
    visit = Visit(draft="Glad it helped!")

    assert "How long did this take you?" in visit.page
    assert "Building a bookshelf in one day" in visit.page
    assert visit.reply_box() == "Glad it helped!"


def test_one_click_sends_the_draft_once() -> None:
    visit = Visit(draft="Glad it helped!")

    visit.click_send()

    assert visit.platform.received == [("sample-1", "Glad it helped!")]
    assert "How long did this take you?" not in visit.page


def test_the_text_the_owner_typed_is_sent_instead_of_the_draft() -> None:
    visit = Visit(draft="Glad it helped!")

    visit.click_send(typed="About nine hours.")

    assert visit.platform.received == [("sample-1", "About nine hours.")]


def test_a_second_click_sends_nothing_more() -> None:
    visit = Visit()
    page_before_sending = visit.page
    visit.click_send()

    visit.page = page_before_sending
    visit.click_send()

    assert len(visit.platform.received) == 1
    assert "no longer open" in visit.page


def test_a_link_from_the_model_never_reaches_the_platform() -> None:
    visit = Visit(draft="More on https://example.com")

    visit.click_send()

    assert visit.platform.received == []
    assert "Not sent: no links" in visit.page


def test_a_link_from_the_owner_never_reaches_the_platform_and_can_be_corrected() -> None:
    visit = Visit()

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
def test_no_broken_rule_reaches_the_platform(text: str, reason: str) -> None:
    visit = Visit()

    visit.click_send(typed=text)

    assert visit.platform.received == []
    assert f"Not sent: {reason}." in visit.page
