"""A model with prepared answers. It costs nothing and needs no account."""

from collections.abc import Mapping

from comment_agent.drafter import Draft


class FakeDrafter:
    def __init__(self, answer: Draft, answers_by_comment: Mapping[str, Draft] | None = None) -> None:
        self._answer = answer
        self._answers_by_comment = answers_by_comment or {}
        self.asked: list[tuple[str, str, str]] = []
        self.fails_on: set[str] = set()

    def draft(self, persona: str, video_title: str, comment: str) -> Draft:
        self.asked.append((persona, video_title, comment))
        if comment in self.fails_on:
            raise ConnectionError
        return self._answers_by_comment.get(comment, self._answer)
