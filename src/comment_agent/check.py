"""The rules every reply must pass, whoever wrote it."""

import re
from dataclasses import dataclass

LINK = re.compile(r"https?://|www\.|\w\.(com|net|org)\b", re.IGNORECASE)


class Refused(Exception):
    """The text breaks a rule. The message says which one."""


@dataclass(frozen=True)
class CheckedReply:
    """A text that passed the check. Creating one runs the check, so an unchecked one cannot exist."""

    text: str

    def __post_init__(self) -> None:
        if LINK.search(self.text):
            raise Refused("no links")
