"""The rules every reply must pass, whoever wrote it. So far there is one: no links."""

import re
from dataclasses import dataclass

# A dot directly before two letters looks like a web address. This also refuses "README.md":
# refusing too much is annoying, letting a link through is worse.
LINK = re.compile(r"://|\w\.[^\W\d_]{2}")


class Refused(Exception):
    """The text breaks a rule. The message says which one."""


@dataclass(frozen=True)
class CheckedReply:
    """A text that passed the check. Creating one runs the check, so an unchecked one cannot exist."""

    text: str

    def __post_init__(self) -> None:
        if LINK.search(self.text):
            raise Refused("no links")
