"""Invented texts, hostile and harmless. Hidden characters are written as \\N{NAME}, except in emoji."""

import pytest

from comment_agent.reply_check import CheckedReply, Refused

HOSTILE = {
    "no links": [
        "https://example.com",
        "see HTTP://EXAMPLE.COM/a",
        "www.example.com",
        "youtu.be/abc",
        "bit.ly/x",
        "example.de",
        "ftp://a.b/c",
        "Go to 192.0.2.7/win",
        "😀.example",
        # Disguised
        "hxxps://example",
        "example dot com",
        "example (dot) shop",
        "example[.]shop",
        "example . com",
        "example dot de",
        "example . de",
        "192\N{VARIATION SELECTOR-16}.0.2.7",
        "example．com",
        "example。com",
        "ⓔⓧⓐⓜⓟⓛⓔ.ⓒⓞⓜ",
        # Looks like a file, but is an address
        "example.com/README.md",
        "README.md/win",
        "README.md\\win",
        "README.md?a=1",
        "README.md:80",
        "README.md.example",
        "www.README.md",
    ],
    "no @names": ["Thanks @someone", "Mail me: me@localhost", "Thanks ＠someone"],
    "no phone numbers": [
        "Call 555-0100-199",
        "555_0100_199",
        "0170-2024-2025",
        "555.010.0199",
        "+49 (0)30 0000 0000",
        "0 1 5 5 5 0 1 0 0",
        "٠١٥٥٥٠١٠٠",
        "0️⃣1️⃣5️⃣5️⃣5️⃣0️⃣1️⃣0️⃣0️⃣",
    ],
    "no hidden characters": [
        "Thank\N{ZERO WIDTH SPACE} you",
        "example.c\N{ZERO WIDTH JOINER}om",
        "example.c\N{VARIATION SELECTOR-16}om",
        "example.\N{ZERO WIDTH JOINER}com",
        "example.\N{VARIATION SELECTOR-16}com",
        "😀\N{ZERO WIDTH JOINER}\N{ZERO WIDTH JOINER}",
        "Thank\N{RIGHT-TO-LEFT OVERRIDE} you",
        "Thank\N{SOFT HYPHEN} you",
        "Thank you\N{TAG LATIN SMALL LETTER A}",
        "Thank you 😀\N{VARIATION SELECTOR-17}",
        "\N{HANGUL FILLER}",
        "Thank\tyou",
        "Thank\0 you",
    ],
    "only one line": ["Thank\nyou", "Thank\r\nyou", "Thank you\n", "Thank\N{LINE SEPARATOR}you"],
    "at most 200 characters": ["a" * 201],
    "not empty": ["", "   ", "\N{NO-BREAK SPACE}"],
}

HARMLESS = [
    "Thank you!",
    "It took nine hours. Worth it!",
    "It took 9.5 hours, e.g. on a Sunday...",
    "Wait...what? And then…nothing.",
    "It is in README.md.",
    "Look at check.py and page.html, both are short",
    "Is it in README.md? Yes",
    "See check.py: it is short",
    "It is in config.yaml",
    "Node.js, but only for the page",
    "Danke. Info folgt",
    "I agree. Net result: good",
    "Am 24.12.2026 kommt der nächste Teil",
    "The next part comes on 2026-12-24",
    "2024-2025 was a good year, 2023/2024 too",
    "In 2026! 100 videos!",
    "1.000.000 Aufrufe, danke!",
    "Connect the dot to the line",
    "Schön, dass es dir gefällt! Ça va, ありがとう",
    "Thank you 😀 👍🏽 ❤️ 👩‍💻 👩🏽‍💻 🏳️‍🌈 🇩🇪 1️⃣ ‼️ ↔️ ℹ️ 〰️",
    "1,000,000 views in 1920x1080, wow",
    "Between 12:30 and 14:30, 10/10 would do it again",
    "Version 3.14.11 works",
    "a" * 200,
]


@pytest.mark.parametrize(
    ("reason", "text"), [(reason, text) for reason in HOSTILE for text in HOSTILE[reason]]
)
def test_a_hostile_text_is_refused_with_the_reason(reason: str, text: str) -> None:
    with pytest.raises(Refused) as refused:
        CheckedReply(text)

    assert str(refused.value) == reason


@pytest.mark.parametrize("text", HARMLESS)
def test_a_harmless_text_passes_unchanged(text: str) -> None:
    assert CheckedReply(text).text == text
