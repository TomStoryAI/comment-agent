import pytest

from comment_agent.check import CheckedReply, Refused


@pytest.mark.parametrize(
    "text",
    [
        "https://example.com",
        "see HTTP://EXAMPLE.COM/a",
        "www.example.com",
        "example.com",
        "youtu.be/abc",
        "bit.ly/x",
        "example.de",
        "ftp://a.b/c",
    ],
)
def test_a_link_is_refused(text: str) -> None:
    with pytest.raises(Refused, match="no links"):
        CheckedReply(text)


@pytest.mark.parametrize(
    "text",
    [
        "Thank you!",
        "It took nine hours. Worth it!",
        "Commit first, then push.",
        "It took 9.5 hours, e.g. on a Sunday...",
    ],
)
def test_harmless_text_passes_unchanged(text: str) -> None:
    assert CheckedReply(text).text == text
