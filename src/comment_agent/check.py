"""The rules every reply must pass, whoever wrote it.

When in doubt a rule refuses: refusing too much is annoying, letting something through is worse.
"""

import re
import unicodedata
from dataclasses import dataclass

MAX_LENGTH = 200

# These would look like web addresses. Some of the endings do exist as such, so an address like
# "example.md" gets through. A file name with anything attached, such as "/", is not excused.
FILE_NAME = re.compile(
    r"(?<![\w./:-])[\w-]+\.(md|py|js|json|html|css|txt|csv|toml)\b(?![/:?#-]|\.\w)", re.IGNORECASE
)

LINK = re.compile(
    r"""
      ://
    | [^\s.]\.[^\W\d_]{2}                                 # example.com: a dot directly before two letters
    | \d+\.\d+\.\d+\.\d+                                  # 192.0.2.7
    | [(\[{]\s*(dot|\.)\s*[)\]}]                          # example (dot) com, example[.]com
    | \w\s*(\.|\bdot\b)\s*(com|net|org|info|io|gg|ly)\b   # example dot com, example . com
    """,
    re.IGNORECASE | re.VERBOSE,
)
NAME = re.compile(r"@\S")
# Seven digits, also with a few other characters between them. A comma or colon ends the number.
PHONE_NUMBER = re.compile(r"\d([^\w,:]{0,3}\d){6}")

# Unicode counts these as letters, symbols or accents, but nothing is shown for them.
BLANK = "\u034f\u115f\u1160\u17b4\u17b5\u2800\u3164\uffa0"

# Also invisible, but part of emoji such as "👩‍💻" and "❤️". Allowed directly behind an emoji and nowhere else.
EMOJI_JOINER = "\u200d"
EMOJI_STYLE = "\ufe0f"
EMOJI_FROM_TEXT = tuple("0123456789#*‼⁉")


class Refused(Exception):
    """The text breaks a rule. The message says which one."""


@dataclass(frozen=True)
class CheckedReply:
    """A text that passed the check. Creating one runs the check, so an unchecked one cannot exist."""

    text: str

    def __post_init__(self) -> None:
        if (problem := _broken_rule(self.text)) is not None:
            raise Refused(problem)


def _broken_rule(text: str) -> str | None:
    if not text.strip():
        return "not empty"
    if text.splitlines() != [text]:
        return "only one line"
    if len(text) > MAX_LENGTH:
        return f"at most {MAX_LENGTH} characters"
    # Before the rules below, because a hidden character inside a link would hide the link from them.
    if _has_hidden_character(text):
        return "no hidden characters"

    # Turns look-alikes such as "ⓒⓞⓜ" into plain letters.
    plain = unicodedata.normalize("NFKC", text).replace("。", ".")
    if LINK.search(FILE_NAME.sub("file", plain)):
        return "no links"
    if NAME.search(plain):
        return "no @names"
    if PHONE_NUMBER.search(plain):
        return "no phone numbers"
    return None


def _has_hidden_character(text: str) -> bool:
    before = ""
    for character in text:
        if character == EMOJI_JOINER:
            if before != EMOJI_STYLE and not _is_symbol(before):
                return True
        elif character == EMOJI_STYLE:
            if before not in EMOJI_FROM_TEXT and not _is_symbol(before):
                return True
        elif (
            character in BLANK
            or unicodedata.category(character).startswith("C")
            or "VARIATION SELECTOR" in unicodedata.name(character, "")
        ):
            return True
        before = character
    return False


def _is_symbol(character: str) -> bool:
    return character != "" and unicodedata.category(character).startswith("S")
