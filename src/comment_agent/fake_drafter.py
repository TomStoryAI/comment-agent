"""A model with prepared answers. It costs nothing and needs no account."""

from collections.abc import Mapping

from comment_agent.drafter import Draft, Result


class FakeDrafter:
    def __init__(
        self, answer: Draft | None, answers_by_comment: Mapping[str, Draft] | None = None, cost: int = 0
    ) -> None:
        self._answer = answer
        self._answers_by_comment = answers_by_comment or {}
        self._cost = cost
        self.asked: list[tuple[str, str, str]] = []
        self.fails_on: set[str] = set()

    def draft(self, persona: str, video_title: str, comment: str) -> Result:
        self.asked.append((persona, video_title, comment))
        if comment in self.fails_on:
            raise ConnectionError
        return Result(self._answers_by_comment.get(comment, self._answer), self._cost)
