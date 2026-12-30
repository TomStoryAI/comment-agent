"""The rules every reply must pass, whoever wrote it.

When in doubt a rule refuses: refusing too much is annoying, letting something through is worse.
"""

import re
import unicodedata
from dataclasses import dataclass

MAX_LENGTH = 200

LINK = re.compile(
    r"""
      ://
    | [^\s.]\.[^\W\d_]{2}                                   # example.com: a dot directly before two letters
    | \d+\.\d+\.\d+\.\d+                                    # 192.0.2.7
    | [(\[{]\s*(dot|\.)\s*[)\]}]                            # example (dot) com, example[.]com
    | \w\s+(\.|dot\b)\s*(com|net|org|info|io|co|de|shop)\b  # example dot com, example . com
    """,
    re.IGNORECASE | re.VERBOSE,
)
# Would look like a link. Only allowed as a word of its own, so "README.md/win" stays a link.
# Some of these endings exist as web addresses too, so "example.md" gets through.
FILE_NAME = re.compile(
    r"""
    (?<!\S)[("']?[\w-]+
    \.(md|py|js|ts|json|yaml|yml|toml|html|css|txt|csv|lock|png|jpg|mp4)
    (?=[.,;:!?)"']*(\s|$))
    """,
    re.IGNORECASE | re.VERBOSE,
)

NAME = re.compile(r"@\S")

# Seven digits, also with a few separators between them. U+20E3 is the box around the digit in "1️⃣".
PHONE_NUMBER = re.compile(r"\d([\s()./+_\u20e3–-]{0,3}\d){6}")
# Would look like a phone number.
DATE_OR_BIG_NUMBER = re.compile(
    r"""
    (?<![\d./-])(
      \d{1,2}[./-]\d{1,2}[./-]\d{4}           # 24.12.2026
    | \d{4}-\d{2}-\d{2}                       # 2026-12-24
    | (19|20)\d{2}\s?[/–-]\s?(19|20)\d{2}     # 2025-2026
    | [1-9]\d{0,2}(\.\d{3})+                  # 1.000.000
    )(?![./-]?\d)
    """,
    re.VERBOSE,
)

# Unicode counts these as letters, symbols or accents, but nothing is shown for them.
BLANK = (
    "\N{HANGUL FILLER}\N{HALFWIDTH HANGUL FILLER}\N{HANGUL CHOSEONG FILLER}\N{HANGUL JUNGSEONG FILLER}"
    "\N{KHMER VOWEL INHERENT AQ}\N{KHMER VOWEL INHERENT AA}\N{BRAILLE PATTERN BLANK}"
    "\N{COMBINING GRAPHEME JOINER}"
)
# Not shown either, but many emoji are built with them: "👩‍💻" is a woman, a joiner and a laptop.
EMOJI_PARTS = "\N{ZERO WIDTH JOINER}\N{VARIATION SELECTOR-16}"
# Emoji are built on symbols, and on these characters too.
EMOJI_BASES = "0123456789#*‼⁉ℹ〰\N{VARIATION SELECTOR-16}"


class Refused(Exception):
    """The text breaks a rule. The message says which one."""


@dataclass(frozen=True)
class CheckedReply:
    """A text that passed the check. Creating one runs the check, so an unchecked one cannot exist."""

    text: str

    def __post_init__(self) -> None:
        if problem := _broken_rule(self.text):
            raise Refused(problem)


def _broken_rule(text: str) -> str | None:
    if not text.strip():
        return "not empty"
    if text.splitlines() != [text]:
        return "only one line"
    if len(text) > MAX_LENGTH:
        return f"at most {MAX_LENGTH} characters"
    if _has_hidden_character(text):
        return "no hidden characters"

    # Turns look-alikes such as "ⓒⓞⓜ" into plain letters, and takes out what could still split a link.
    plain = unicodedata.normalize("NFKC", text).replace("。", ".")
    plain = re.sub(f"[{EMOJI_PARTS}]", "", plain)
    if LINK.search(FILE_NAME.sub("file", plain)):
        return "no links"
    if NAME.search(plain):
        return "no @names"
    if PHONE_NUMBER.search(DATE_OR_BIG_NUMBER.sub("number", plain)):
        return "no phone numbers"
    return None


def _has_hidden_character(text: str) -> bool:
    before = " "
    for character in text:
        kind = unicodedata.category(character)
        if character in EMOJI_PARTS:
            if before not in EMOJI_BASES and not unicodedata.category(before).startswith("S"):
                return True
        # "C" are control characters and other invisible ones.
        elif kind.startswith("C") or character in BLANK:
            return True
        elif "VARIATION SELECTOR" in unicodedata.name(character, ""):
            return True
        before = character
    return False
