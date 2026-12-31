"""Plays another website that is open in the owner's browser, and a stranger who writes HTML in a comment."""

import pytest
from flask.testing import FlaskClient

from comment_agent.desk import Desk
from comment_agent.drafter import Draft, Kind
from comment_agent.fake_drafter import FakeDrafter
from comment_agent.fake_platform import FakePlatform
from comment_agent.store import Store
from comment_agent.video_platform import Comment
from comment_agent.web import create_app

SEND = "/comments/sample-1/send"
REPLY = {"text": "Thank you!"}


@pytest.fixture
def platform() -> FakePlatform:
    return FakePlatform()


@pytest.fixture
def browser(platform: FakePlatform, store: Store) -> FlaskClient:
    desk = Desk(platform, FakeDrafter(Draft(Kind.REPLY, "Thank you!")), "", store)
    desk.refresh()
    return create_app(desk).test_client()


# A browser says in the "Origin" header which website a form was sent from. A website cannot change that.
@pytest.mark.parametrize(
    "origin",
    ["https://other.example", "http://localhost:3000", "https://localhost", "http://127.0.0.1", "null"],
)
def test_a_form_on_another_website_cannot_send(
    origin: str, browser: FlaskClient, platform: FakePlatform
) -> None:
    answer = browser.post(SEND, data=REPLY, headers={"Origin": origin})

    assert answer.status_code == 403
    assert platform.received == []


def test_a_form_on_another_website_cannot_refresh(browser: FlaskClient) -> None:
    # Every round of drafts will cost money.
    answer = browser.post("/refresh", headers={"Origin": "https://other.example"})

    assert answer.status_code == 403


def test_a_form_on_another_website_cannot_dismiss(browser: FlaskClient) -> None:
    answer = browser.post("/comments/sample-1/dismiss", headers={"Origin": "https://other.example"})

    assert answer.status_code == 403
    assert "How long did this take you?" in browser.get("/").text


@pytest.mark.parametrize("answer_of_the_owner", ["there", "not-there"])
def test_a_form_on_another_website_cannot_say_whether_a_reply_arrived(
    answer_of_the_owner: str, browser: FlaskClient, platform: FakePlatform
) -> None:
    platform.loses_its_answer = True
    browser.post(SEND, data=REPLY, headers={"Origin": "http://localhost"})

    answer = browser.post(
        f"/comments/sample-1/{answer_of_the_owner}", headers={"Origin": "https://other.example"}
    )

    assert answer.status_code == 403
    assert "It is not there" in browser.get("/").text


def test_a_request_that_does_not_say_where_it_comes_from_cannot_send(
    browser: FlaskClient, platform: FakePlatform
) -> None:
    answer = browser.post(SEND, data=REPLY)

    assert answer.status_code == 403
    assert platform.received == []


def test_a_foreign_host_name_that_leads_to_this_computer_cannot_read_or_send(
    browser: FlaskClient, platform: FakePlatform
) -> None:
    # The owner of a website can point its name at 127.0.0.1. For the browser, our page is then part of it.
    website = "http://other.example"

    page = browser.get("/", base_url=website)
    answer = browser.post(SEND, base_url=website, data=REPLY, headers={"Origin": website})

    assert page.status_code == 400
    assert "How long did this take you?" not in page.text
    assert answer.status_code == 400
    assert platform.received == []


@pytest.mark.parametrize("address", ["http://127.0.0.1:5000", "http://localhost:5000"])
def test_our_own_page_can_send_under_both_of_its_addresses(
    address: str, browser: FlaskClient, platform: FakePlatform
) -> None:
    browser.post(SEND, base_url=address, data=REPLY, headers={"Origin": address})

    assert platform.received == [("sample-1", "Thank you!")]


def test_another_website_cannot_show_our_page_inside_its_own(browser: FlaskClient) -> None:
    # Otherwise it could lay our button invisibly under one of its own, and the owner would click it.
    page = browser.get("/")
    page_after_refusal = browser.post(
        SEND, data={"text": "example.com"}, headers={"Origin": "http://localhost"}
    )

    for answer in (page, page_after_refusal):
        assert "Send this reply" in answer.text
        assert "frame-ancestors 'none'" in answer.headers["Content-Security-Policy"]


def test_html_in_a_comment_or_a_draft_is_shown_as_plain_text(store: Store) -> None:
    html = "</textarea><script>alert(1)</script>"
    comment = Comment(id="1", author=f"author {html}", text=f"text {html}", video_title=f"title {html}")
    desk = Desk(FakePlatform([comment]), FakeDrafter(Draft(Kind.REPLY, f"draft {html}")), "", store)
    desk.refresh()

    page = create_app(desk).test_client().get("/").text

    assert "<script" not in page
    for part in ("author", "text", "title", "draft"):
        assert f"{part} &lt;/textarea&gt;&lt;script&gt;" in page


def test_html_in_a_refused_text_is_shown_as_plain_text(browser: FlaskClient) -> None:
    typed = "</textarea><script src=//example.com></script>"

    page = browser.post(SEND, data={"text": typed}, headers={"Origin": "http://localhost"}).text

    assert "Not sent: no links." in page
    assert "<script" not in page
    assert "&lt;/textarea&gt;&lt;script" in page
