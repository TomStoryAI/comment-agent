"""A model that always gives the same answer. It costs nothing and needs no account."""


class FakeDrafter:
    def __init__(self, text: str) -> None:
        self._text = text

    def draft(self, video_title: str, comment: str) -> str:
        return self._text
