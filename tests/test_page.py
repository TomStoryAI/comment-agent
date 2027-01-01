"""Uses the program the way the owner does: open the page, click, see what reached the platform."""

import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from html import unescape
from pathlib import Path
from threading import Barrier, Event
from time import monotonic, sleep

import pytest

from comment_agent.__main__ import be_the_only_copy, choose_drafter, read_persona, start_background_work
from comment_agent.desk import Desk
from comment_agent.drafter import Draft, Kind, Result
from comment_agent.fake_drafter import FakeDrafter
from comment_agent.fake_platform import FakePlatform
from comment_agent.reply_check import CheckedReply
from comment_agent.sample import SAMPLE_COMMENTS, SAMPLE_DRAFTS
from comment_agent.store import Entry, State, Store
from comment_agent.video_platform import Comment
from comment_agent.web import create_app

PERSONA = "You are friendly."


class Clock:
    """Shows the time the test sets, so that no test has to wait."""

    def __init__(self) -> None:
        self.now = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


class Visit:
    """One start of the program, with a browser in front and a fake platform behind."""

    def __init__(
        self,
        store: Store,
        draft: str = "Thank you!",
        platform: FakePlatform | None = None,
        clock: Clock | None = None,
        drafter: FakeDrafter | None = None,
    ) -> None:
        self.platform = platform or FakePlatform()
        self.clock = clock or Clock()
        self.drafter = drafter or FakeDrafter(Draft(Kind.REPLY, draft))
        self.desk = Desk(self.platform, self.drafter, PERSONA, store, self.clock)
        self._browser = create_app(self.desk).test_client()
        self.page = ""
        self.desk.refresh()
        self.open()

    def open(self) -> None:
        self.page = self._browser.get("/").text

    def click_send(self, typed: str | None = None) -> None:
        """Sends the form on the page as it is, or with the text the owner typed instead."""
        [address] = re.findall(r'action="([^"#]+/send)#', self.page)
        text = self.reply_box() if typed is None else typed
        self.post(address, {"text": text})

    def click_dismiss(self) -> None:
        [address] = re.findall(r'formaction="([^"]+/dismiss)"', self.page)
        self.post(address, {})

    def click_refresh(self) -> None:
        self.post("/refresh", {})

    def click_it_is_there(self) -> None:
        [address] = re.findall(r'action="([^"]+/there)"', self.page)
        self.post(address, {})

    def click_it_is_not_there(self) -> None:
        [address] = re.findall(r'formaction="([^"]+/not-there)"', self.page)
        self.post(address, {})

    def after(self, minutes: int) -> None:
        """Lets time pass, lets the program do its regular work, and opens the page again."""
        self.clock.now += timedelta(minutes=minutes)
        self.desk.do_what_is_due()
        self.open()

    def post(self, address: str, form: dict[str, str]) -> None:
        self.page = self._browser.post(
            address, data=form, headers={"Origin": "http://localhost"}, follow_redirects=True
        ).text

    def reply_box(self) -> str:
        [text] = self.reply_boxes()
        return text

    def reply_box_under(self, comment: str) -> str:
        [text] = re.findall(re.escape(comment) + r".*?<textarea[^>]*>(.*?)</textarea>", self.page, re.DOTALL)
        return unescape(text)

    def reply_boxes(self) -> list[str]:
        return [
            unescape(text) for text in re.findall(r"<textarea[^>]*>(.*?)</textarea>", self.page, re.DOTALL)
        ]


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


def test_a_draft_that_breaks_a_rule_is_not_shown_and_the_owner_can_write_a_reply(store: Store) -> None:
    visit = Visit(store, draft="More on https://example.com")

    assert "example.com" not in visit.page
    assert "The draft broke a rule: no links." in visit.page
    assert visit.reply_box() == ""

    visit.click_send(typed="Plans are coming soon.")
    assert visit.platform.received == [("sample-1", "Plans are coming soon.")]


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


@pytest.fixture
def unclear(store: Store) -> Visit:
    """The owner has clicked on send. The reply has arrived, but the platform's answer got lost."""
    visit = Visit(store)
    visit.platform.loses_its_answer = True
    visit.click_send()
    return visit


UNCLEAR = "nobody knows whether it arrived"
ASKS_ME = "did not find it"


def test_an_unclear_reply_is_explained_and_locked_also_after_a_restart(store: Store) -> None:
    visit = Visit(store)
    old_page = visit.page
    visit.platform.loses_its_answer = True
    visit.platform.shows_replies = False  # A new reply may take a while to show up.
    visit.click_send()

    for page in (visit.page, Visit(store, platform=visit.platform, clock=visit.clock).page):
        assert UNCLEAR in page
        assert "How long did this take you?" in page
        assert "Send this reply" not in page
        assert "Reply sent." not in page
        assert "Nothing is waiting for you" not in page

    visit.page = old_page
    visit.click_send()

    assert "Not sent: a reply was started and may have arrived." in visit.page
    assert len(visit.platform.received) == 1


def test_a_crash_while_sending_leaves_the_comment_locked_and_explained(store: Store) -> None:
    class Crash(BaseException):
        pass

    class CrashingPlatform(FakePlatform):
        def reply(self, comment_id: str, reply: CheckedReply) -> None:
            raise Crash

    with pytest.raises(Crash):
        Visit(store, platform=CrashingPlatform()).click_send()

    after_restart = Visit(store)

    assert UNCLEAR in after_restart.page
    assert "Send this reply" not in after_restart.page
    assert ASKS_ME not in after_restart.page
    after_restart.after(minutes=20)
    assert ASKS_ME in after_restart.page


def test_after_20_minutes_a_reply_that_is_there_counts_as_sent(unclear: Visit, store: Store) -> None:
    unclear.after(minutes=19)
    assert UNCLEAR in unclear.page

    unclear.after(minutes=1)

    assert "Nothing is waiting for you" in unclear.page
    assert "Nothing is waiting for you" in Visit(store).page
    assert len(unclear.platform.received) == 1


def test_a_reply_that_is_not_there_after_20_minutes_stays_locked_and_the_page_asks(unclear: Visit) -> None:
    unclear.platform.shows_replies = False

    unclear.after(minutes=20)
    assert ASKS_ME in unclear.page
    assert "Send this reply" not in unclear.page

    unclear.after(minutes=60)
    assert ASKS_ME in unclear.page
    assert len(unclear.platform.received) == 1


def test_a_look_that_fails_is_repeated_20_minutes_later(unclear: Visit) -> None:
    unclear.platform.is_unreachable = True
    unclear.after(minutes=20)
    unclear.platform.is_unreachable = False

    unclear.after(minutes=19)
    assert UNCLEAR in unclear.page
    assert ASKS_ME not in unclear.page

    unclear.after(minutes=1)
    assert "Nothing is waiting for you" in unclear.page


def test_an_overdue_look_happens_at_the_first_chance_after_a_restart(unclear: Visit, store: Store) -> None:
    unclear.clock.now += timedelta(hours=8)
    after_restart = Visit(store, platform=unclear.platform, clock=unclear.clock)

    after_restart.after(minutes=0)

    assert "Nothing is waiting for you" in after_restart.page


@pytest.mark.parametrize("minutes", [0, 20])
def test_it_is_there_closes_the_comment(unclear: Visit, store: Store, minutes: int) -> None:
    unclear.platform.shows_replies = False
    unclear.after(minutes)

    unclear.click_it_is_there()

    assert "Nothing is waiting for you" in unclear.page
    assert "Nothing is waiting for you" in Visit(store).page
    assert len(unclear.platform.received) == 1


@pytest.mark.parametrize("minutes", [0, 20])
def test_it_is_not_there_opens_the_comment_again_and_sends_nothing(
    unclear: Visit, store: Store, minutes: int
) -> None:
    unclear.platform.shows_replies = False
    unclear.after(minutes)

    unclear.click_it_is_not_there()

    assert UNCLEAR not in unclear.page
    assert unclear.reply_box() == "Thank you!"
    assert len(unclear.platform.received) == 1

    unclear.platform.loses_its_answer = False
    unclear.click_send(typed="About nine hours.")
    assert unclear.platform.received[1:] == [("sample-1", "About nine hours.")]


def test_a_wrong_it_is_not_there_does_not_lead_to_a_second_reply(unclear: Visit) -> None:
    unclear.click_it_is_not_there()
    unclear.click_send()

    assert "Not sent: the channel has already answered this comment." in unclear.page
    assert len(unclear.platform.received) == 1


def test_an_old_page_cannot_open_a_comment_that_is_already_settled(unclear: Visit) -> None:
    old_page = unclear.page
    unclear.click_it_is_there()

    unclear.page = old_page
    unclear.click_it_is_not_there()

    assert "Nothing changed: this reply is not waiting for your answer." in unclear.page
    assert "Send this reply" not in unclear.page


def test_a_send_that_hangs_for_longer_than_20_minutes_cannot_lead_to_a_second_reply(store: Store) -> None:
    class HangingPlatform(FakePlatform):
        def reply(self, comment_id: str, reply: CheckedReply) -> None:
            visit.after(minutes=21)
            assert "being sent right now" in visit.page
            assert "Nothing is waiting for you" not in visit.page
            visit.post(f"/comments/{comment_id}/not-there", {})
            assert "Nothing changed" in visit.page
            visit.page = old_page
            visit.click_send()
            super().reply(comment_id, reply)

    visit = Visit(store, platform=HangingPlatform())
    old_page = visit.page

    visit.click_send()

    assert "Reply sent." in visit.page
    assert "Nothing is waiting for you" in visit.page
    assert len(visit.platform.received) == 1


def test_an_unclear_reply_is_shown_even_if_the_platform_does_not_list_its_comment(
    unclear: Visit, store: Store
) -> None:
    visit = Visit(store, platform=FakePlatform([]), clock=unclear.clock)
    assert "Comment sample-1" in visit.page

    visit.click_it_is_not_there()

    assert "The comment is no longer locked." in visit.page


def test_the_program_looks_by_itself_in_the_background(unclear: Visit) -> None:
    unclear.clock.now += timedelta(hours=8)

    start_background_work(unclear.desk)

    end = monotonic() + 5
    while "Nothing is waiting for you" not in unclear.page and monotonic() < end:
        unclear.open()
    assert "Nothing is waiting for you" in unclear.page


def test_the_owner_has_the_last_word_when_the_program_looks_at_the_same_moment(store: Store) -> None:
    class OwnerClicksMeanwhile(FakePlatform):
        def has_answered(self, comment_id: str) -> bool:
            if self.received:
                visit.click_it_is_there()
            return False

    visit = Visit(store, platform=OwnerClicksMeanwhile())
    visit.platform.loses_its_answer = True
    visit.click_send()

    visit.after(minutes=20)

    assert "Nothing is waiting for you" in visit.page


def test_nothing_is_sent_when_the_platform_cannot_be_reached_before_sending(store: Store) -> None:
    visit = Visit(store)
    visit.platform.is_unreachable = True

    visit.click_send(typed="About nine hours.")

    assert "Not sent: the platform cannot be reached" in visit.page
    assert visit.reply_box() == "About nine hours."
    assert visit.platform.received == []


def comments(count: int) -> list[Comment]:
    return [Comment(f"id-{n}", "Sample Viewer", f"Question {n}?", "A video") for n in range(count)]


def test_the_model_gets_the_persona_the_title_and_the_comment_but_no_name(store: Store) -> None:
    visit = Visit(store)

    assert visit.drafter.asked == [
        (PERSONA, "Building a bookshelf in one day", "How long did this take you?"),
    ]


@pytest.mark.parametrize(
    ("kind", "note"),
    [
        (Kind.SKIP, "The model suggests to skip this one."),
        (Kind.FOR_OWNER, "The model says: this one is for you."),
    ],
)
def test_the_page_shows_when_the_model_has_no_reply(store: Store, kind: Kind, note: str) -> None:
    visit = Visit(store, drafter=FakeDrafter(Draft(kind)))

    assert note in visit.page
    assert visit.reply_box() == ""


def test_a_round_writes_at_most_20_drafts_and_says_how_many_are_left(store: Store) -> None:
    visit = Visit(store, platform=FakePlatform(comments(45)))
    assert visit.reply_boxes() == ["Thank you!"] * 20 + [""] * 25
    assert "25 comments have no draft yet." in visit.page

    visit.click_refresh()
    assert "5 comments have no draft yet." in visit.page

    visit.click_refresh()
    assert visit.reply_boxes() == ["Thank you!"] * 45
    assert "no draft yet" not in visit.page
    assert len(visit.drafter.asked) == 45
    assert visit.platform.received == []


def test_a_draft_that_fails_does_not_affect_the_others_and_refresh_tries_again(store: Store) -> None:
    drafter = FakeDrafter(Draft(Kind.REPLY, "Thank you!"))
    drafter.fails_on = {"Question 1?"}
    visit = Visit(store, platform=FakePlatform(comments(3)), drafter=drafter)

    assert [visit.reply_box_under(f"Question {n}?") for n in range(3)] == ["Thank you!", "", "Thank you!"]
    assert visit.page.count("The draft failed.") == 1

    drafter.fails_on = set()
    visit.click_refresh()

    assert visit.reply_boxes() == ["Thank you!"] * 3
    assert "The draft failed." not in visit.page
    assert len(drafter.asked) == 4


def test_drafts_that_keep_failing_do_not_block_the_ones_behind_them(store: Store) -> None:
    drafter = FakeDrafter(Draft(Kind.REPLY, "Thank you!"))
    drafter.fails_on = {f"Question {n}?" for n in range(20)}
    visit = Visit(store, platform=FakePlatform(comments(21)), drafter=drafter)

    visit.click_refresh()

    assert visit.reply_box_under("Question 20?") == "Thank you!"


def test_every_failed_draft_gets_another_try_before_one_gets_a_third(store: Store) -> None:
    drafter = FakeDrafter(Draft(Kind.REPLY, "Thank you!"))
    drafter.fails_on = {f"Question {n}?" for n in range(25)}
    visit = Visit(store, platform=FakePlatform(comments(25)), drafter=drafter)
    visit.click_refresh()

    drafter.fails_on = {f"Question {n}?" for n in range(20)}
    visit.click_refresh()

    assert [visit.reply_box_under(f"Question {n}?") for n in range(20, 25)] == ["Thank you!"] * 5


def test_a_comment_the_platform_lists_twice_is_drafted_and_shown_once(store: Store) -> None:
    visit = Visit(store, platform=FakePlatform(comments(1) * 2))

    assert visit.reply_box() == "Thank you!"
    assert len(visit.drafter.asked) == 1


def test_the_page_is_there_while_the_first_drafts_are_being_written(store: Store) -> None:
    page_was_opened = Event()

    class SlowDrafter(FakeDrafter):
        def draft(self, persona: str, video_title: str, comment: str) -> Result:
            assert page_was_opened.wait(timeout=5)
            return super().draft(persona, video_title, comment)

    desk = Desk(FakePlatform(), SlowDrafter(Draft(Kind.REPLY, "Glad it helped!")), PERSONA, store)
    browser = create_app(desk).test_client()

    start_background_work(desk)
    page = browser.get("/").text
    page_was_opened.set()

    assert "Comments and drafts are being collected right now." in page
    assert "Nothing is waiting for you" not in page
    end = monotonic() + 5
    while "are being collected" in page and monotonic() < end:
        page = browser.get("/").text
    assert "Glad it helped!" in page


def test_refresh_finds_new_comments_and_keeps_the_drafts_it_has(store: Store) -> None:
    visit = Visit(store, platform=FakePlatform(comments(1)))

    visit.platform.comments = comments(2)
    visit.click_refresh()

    assert visit.reply_boxes() == ["Thank you!"] * 2
    assert [comment for _, _, comment in visit.drafter.asked] == ["Question 0?", "Question 1?"]
    assert visit.platform.received == []


def test_two_clicks_on_refresh_at_the_same_moment_are_one_round(store: Store) -> None:
    both_have_clicked = Barrier(2, timeout=5)

    class SlowDrafter(FakeDrafter):
        def draft(self, persona: str, video_title: str, comment: str) -> Result:
            if len(self.asked) == 20:
                both_have_clicked.wait()
                sleep(0.2)  # The second click arrives while this round is running.
            return super().draft(persona, video_title, comment)

    visit = Visit(
        store, platform=FakePlatform(comments(60)), drafter=SlowDrafter(Draft(Kind.REPLY, "Thank you!"))
    )

    def click_again() -> None:
        both_have_clicked.wait()
        visit.click_refresh()

    with ThreadPoolExecutor() as threads:
        clicks = [threads.submit(visit.click_refresh), threads.submit(click_again)]
    for click in clicks:
        click.result()

    assert len(visit.drafter.asked) == 40


def test_when_the_platform_cannot_be_reached_the_page_says_so_and_keeps_what_it_has(store: Store) -> None:
    platform = FakePlatform()
    platform.is_unreachable = True
    visit = Visit(store, platform=platform)
    assert "The comments could not be collected" in visit.page
    assert "Nothing is waiting for you" not in visit.page

    platform.is_unreachable = False
    visit.click_refresh()
    assert "could not be collected" not in visit.page
    assert visit.reply_box() == "Thank you!"

    platform.is_unreachable = True
    visit.click_refresh()
    assert "The comments could not be collected" in visit.page
    assert visit.reply_box() == "Thank you!"


def test_refresh_keeps_the_text_of_an_unclear_comment_the_platform_no_longer_lists(unclear: Visit) -> None:
    unclear.platform.comments = []

    unclear.click_refresh()

    assert UNCLEAR in unclear.page
    assert "How long did this take you?" in unclear.page


def test_an_unsent_draft_survives_a_restart_and_is_not_paid_for_twice(store: Store) -> None:
    Visit(store, draft="The first draft.")

    after_restart = Visit(store, draft="Another draft.")

    assert after_restart.reply_box() == "The first draft."
    assert after_restart.drafter.asked == []


def test_a_draft_is_replaced_when_it_is_30_days_old(store: Store) -> None:
    visit = Visit(store, draft="The first draft.")

    visit.clock.now += timedelta(days=29)
    assert Visit(store, draft="A new draft.", clock=visit.clock).reply_box() == "The first draft."

    visit.clock.now += timedelta(days=1)
    assert Visit(store, draft="A new draft.", clock=visit.clock).reply_box() == "A new draft."


def test_a_draft_is_deleted_after_30_days_while_the_program_keeps_running(
    store: Store, tmp_path: Path
) -> None:
    visit = Visit(store, draft="Glad it helped!")

    visit.after(minutes=30 * 24 * 60)

    [file] = tmp_path.iterdir()
    assert b"Glad it helped" not in file.read_bytes()
    assert "1 comment has no draft yet." in visit.page


def test_an_unsent_draft_is_stored_and_a_dismissed_one_is_gone_from_the_file(
    store: Store, tmp_path: Path
) -> None:
    visit = Visit(store, draft="Glad it helped!")
    [file] = tmp_path.iterdir()
    assert b"Glad it helped" in file.read_bytes()

    visit.click_dismiss()

    assert b"Glad it helped" not in file.read_bytes()


def test_a_draft_that_is_ready_after_the_comment_was_dismissed_is_not_kept(
    store: Store, tmp_path: Path
) -> None:
    class DismissedMeanwhile(FakeDrafter):
        def draft(self, persona: str, video_title: str, comment: str) -> Result:
            if visits:
                visits[0].click_dismiss()
            return super().draft(persona, video_title, comment)

    visits: list[Visit] = []
    drafter = DismissedMeanwhile(Draft(Kind.REPLY, "Glad it helped!"))
    drafter.fails_on = {"How long did this take you?"}
    visits.append(Visit(store, drafter=drafter))
    drafter.fails_on = set()

    visits[0].click_refresh()

    [file] = tmp_path.iterdir()
    assert b"Glad it helped" not in file.read_bytes()


def test_the_own_persona_wins_over_the_example(tmp_path: Path) -> None:
    (tmp_path / "persona.example.md").write_text("example", encoding="utf8")
    assert read_persona(tmp_path) == "example"

    (tmp_path / "private").mkdir()
    (tmp_path / "private" / "persona.md").write_text("Grüße", encoding="utf8")
    assert read_persona(tmp_path) == "Grüße"


def test_the_sample_shows_every_kind_of_draft(store: Store) -> None:
    visit = Visit(
        store, platform=FakePlatform(SAMPLE_COMMENTS), drafter=FakeDrafter(Draft(Kind.SKIP), SAMPLE_DRAFTS)
    )

    for note in ("suggests to skip", "this one is for you", "The draft broke a rule"):
        assert note in visit.page
    assert any(visit.reply_boxes())


def test_a_comment_dismissed_while_the_round_runs_costs_nothing(store: Store) -> None:
    class Dismissing(FakeDrafter):
        def draft(self, persona: str, video_title: str, comment: str) -> Result:
            store.add("id-1", Entry(State.DISMISSED))
            return super().draft(persona, video_title, comment)

    visit = Visit(store, platform=FakePlatform(comments(2)), drafter=Dismissing(Draft(Kind.SKIP)))

    assert len(visit.drafter.asked) == 1


def test_the_page_shows_the_cost_of_each_draft_and_the_total(store: Store) -> None:
    drafter = FakeDrafter(Draft(Kind.REPLY, "Thank you!"), cost=90_000)
    visit = Visit(store, platform=FakePlatform(comments(2)), drafter=drafter)

    assert visit.page.count("Cost so far: $0.00009.") == 2
    assert "<dt>Cost of all drafts</dt><dd>$0.00018</dd>" in visit.page


def test_the_total_still_counts_a_sent_comment_after_a_restart(store: Store) -> None:
    drafter = FakeDrafter(Draft(Kind.REPLY, "Thank you!"), cost=90_000)
    Visit(store, drafter=drafter).click_send()

    assert "<dt>Cost of all drafts</dt><dd>$0.00009</dd>" in Visit(store, drafter=drafter).page


def test_an_unusable_answer_counts_too_and_the_next_try_is_added(store: Store) -> None:
    visit = Visit(store, drafter=FakeDrafter(None, cost=90_000))

    assert "The draft failed." in visit.page
    assert "Cost so far: $0.00009." in visit.page

    visit.click_refresh()

    assert "Cost so far: $0.00018." in visit.page
    assert "<dt>Cost of all drafts</dt><dd>$0.00018</dd>" in visit.page


def test_the_log_names_the_cost_but_no_text(store: Store, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="comment_agent"):
        Visit(store, drafter=FakeDrafter(Draft(Kind.REPLY, "Glad it helped!"), cost=90_000))

    assert "$0.00009" in caplog.text
    for private in ("Sample Viewer", "How long", "bookshelf", "Glad it helped"):
        assert private not in caplog.text


def test_without_being_asked_the_program_uses_the_fake_model() -> None:
    assert isinstance(choose_drafter(use_claude=False, use_youtube=False), FakeDrafter)


def test_real_comments_without_a_model_get_no_prepared_answers() -> None:
    assert choose_drafter(use_claude=False, use_youtube=True) is None


def test_a_second_copy_refuses_to_start_until_the_first_has_ended(tmp_path: Path) -> None:
    first = be_the_only_copy(tmp_path)
    with pytest.raises(SystemExit, match="already running"):
        be_the_only_copy(tmp_path)

    first.close()
    be_the_only_copy(tmp_path).close()


def test_the_real_model_without_a_login_ends_with_a_clear_message(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for name in [name for name in os.environ if name.startswith("ANTHROPIC_")]:
        monkeypatch.delenv(name)
    # An empty home folder, so that a real login on this computer is not found.
    for name in ("HOME", "USERPROFILE", "APPDATA"):
        monkeypatch.setenv(name, str(tmp_path))

    with pytest.raises(SystemExit, match="ant auth login"):
        choose_drafter(use_claude=True, use_youtube=False)


def test_the_database_contains_no_names_no_comments_and_no_sent_texts(store: Store, tmp_path: Path) -> None:
    visit = Visit(store, draft="Glad it helped!")
    [file] = tmp_path.iterdir()
    before_sending = file.read_bytes()

    visit.click_send()
    after_sending = file.read_bytes()

    assert b"sample-1" in after_sending
    assert b"Glad it helped" not in after_sending
    for private in (b"Sample Viewer", b"How long", b"bookshelf"):
        assert private not in before_sending
        assert private not in after_sending


def test_the_page_sorts_the_comments_by_what_the_owner_has_to_do(store: Store) -> None:
    visit = Visit(
        store, platform=FakePlatform(SAMPLE_COMMENTS), drafter=FakeDrafter(Draft(Kind.SKIP), SAMPLE_DRAFTS)
    )

    headings = re.findall(r"<h2>(.*?)</h2>", visit.page)

    # The draft with a link is not usable, so it is for the owner too.
    assert headings == ["Ready to send (1)", "For you to write (2)", "Better skipped (1)"]


def test_the_page_names_the_channel_and_counts(unclear: Visit, store: Store) -> None:
    def numbers(page: str) -> dict[str, str]:
        return dict(re.findall(r"<dt>(.*?)</dt><dd>(.*?)</dd>", page))

    assert "<h1>Sample channel</h1>" in unclear.page
    assert numbers(unclear.page)["Locked comments"] == "1"
    assert numbers(unclear.page)["Open comments"] == "0"

    unclear.click_it_is_there()

    assert numbers(unclear.page)["Locked comments"] == "0"
    assert numbers(unclear.page)["Recently sent"] == "1"


def test_only_a_comment_with_a_link_leads_to_the_platform(store: Store) -> None:
    linked = Comment("c1", "Viewer", "Hi!", "Video", "https://platform.example/?v=1&lc=c1")

    visit = Visit(store, platform=FakePlatform([linked, Comment("c2", "Viewer", "Hi!", "Video")]))

    assert re.findall(r'<a href="(.*?)"', visit.page) == ["https://platform.example/?v=1&amp;lc=c1"]


def test_a_refused_reply_is_explained_at_its_own_comment(store: Store) -> None:
    visit = Visit(store, platform=FakePlatform(comments(3)))

    visit.post("/comments/id-1/send", {"text": "www.example.com"})

    [article] = re.findall(r'<article id="comment-id-1">.*?</article>', visit.page, re.DOTALL)
    assert "Not sent: no links." in article
    assert visit.page.count("Not sent") == 1
    # The browser goes there after the click.
    assert '/comments/id-1/send#comment-id-1"' in article
