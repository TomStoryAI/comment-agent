"""The sign-in, with an invented Google and an invented browser. Nothing leaves this computer."""

import json
import webbrowser
from pathlib import Path
from threading import Thread
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen

import pytest
from requests import ConnectionError, PreparedRequest, Response
from requests.adapters import HTTPAdapter

from comment_agent.video_platform import NotAvailable
from comment_agent.youtube_login import sign_in


class InventedGoogle:
    """Answers the questions for a login, and plays the owner who clicks "Allow"."""

    def __init__(self) -> None:
        self.answer_in_the_browser = {"code": "invented-code"}
        self.asked_in_the_browser: list[dict[str, str]] = []
        self.token_requests: list[dict[str, str]] = []
        self.accepts_old_login = True
        self.is_unreachable = False

    def open(self, address: str, **_: Any) -> bool:
        asked = {name: values[0] for name, values in parse_qs(urlsplit(address).query).items()}
        self.asked_in_the_browser.append(asked)
        back = urlencode({"state": asked["state"], **self.answer_in_the_browser})
        address = f"{asked['redirect_uri']}?{back}"
        Thread(target=lambda: urlopen(address).close()).start()
        return True

    def send(self, request: PreparedRequest) -> Response:
        if self.is_unreachable:
            raise ConnectionError
        assert request.url == "https://oauth2.googleapis.com/token"
        body = request.body.decode() if isinstance(request.body, bytes) else str(request.body)
        asked = {name: values[0] for name, values in parse_qs(body).items()}
        self.token_requests.append(asked)
        response = Response()
        if asked["grant_type"] == "refresh_token" and not self.accepts_old_login:
            response.status_code, content = 400, {"error": "invalid_grant"}
        else:
            response.status_code, content = 200, {"access_token": "invented-access", "expires_in": 3600}
            if asked["grant_type"] == "authorization_code":
                content["refresh_token"] = "invented-refresh"
        response._content = json.dumps(content).encode()  # pyright: ignore[reportPrivateUsage]
        response.request = request
        return response


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch) -> InventedGoogle:
    google = InventedGoogle()

    def browser(_name: str | None) -> InventedGoogle:
        return google

    def send(_adapter: HTTPAdapter, request: PreparedRequest, **_: Any) -> Response:
        return google.send(request)

    monkeypatch.setattr(webbrowser, "get", browser)
    monkeypatch.setattr(HTTPAdapter, "send", send)
    return google


@pytest.fixture
def private(tmp_path: Path) -> Path:
    client = {
        "client_id": "invented-client",
        "client_secret": "invented-secret",
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token",
    }
    (tmp_path / "youtube-client.json").write_text(json.dumps({"installed": client}), encoding="utf8")
    return tmp_path


def test_the_first_sign_in_happens_in_the_browser_and_is_kept(google: InventedGoogle, private: Path) -> None:
    sign_in(private)
    sign_in(private)

    [asked] = google.asked_in_the_browser
    assert asked["scope"] == "https://www.googleapis.com/auth/youtube.force-ssl"
    assert asked["redirect_uri"].startswith("http://127.0.0.1:")
    # Another program on this computer that sees the code cannot use it.
    assert asked["code_challenge_method"] == "S256"
    assert "code_verifier" in google.token_requests[0]


def test_a_login_google_no_longer_accepts_leads_to_a_new_one(google: InventedGoogle, private: Path) -> None:
    sign_in(private)
    google.accepts_old_login = False

    sign_in(private)

    assert len(google.asked_in_the_browser) == 2


def test_without_a_connection_the_login_is_kept(google: InventedGoogle, private: Path) -> None:
    sign_in(private)
    google.is_unreachable = True

    with pytest.raises(NotAvailable, match="Google cannot be reached"):
        sign_in(private)

    assert len(google.asked_in_the_browser) == 1


def test_a_no_in_the_browser_ends_the_sign_in(google: InventedGoogle, private: Path) -> None:
    google.answer_in_the_browser = {"error": "access_denied"}

    with pytest.raises(NotAvailable, match="not finished"):
        sign_in(private)

    assert not (private / "youtube-token.json").exists()


def test_an_answer_that_does_not_belong_to_our_question_is_refused(
    google: InventedGoogle, private: Path
) -> None:
    google.answer_in_the_browser = {"code": "foreign-code", "state": "foreign"}

    with pytest.raises(NotAvailable, match="not finished"):
        sign_in(private)

    assert google.token_requests == []


def test_a_wrong_client_file_is_named(google: InventedGoogle, private: Path) -> None:
    (private / "youtube-client.json").write_text('{"something": "else"}', encoding="utf8")

    with pytest.raises(NotAvailable, match="youtube-client.json is not the file"):
        sign_in(private)


def test_a_missing_client_file_says_where_to_get_it(tmp_path: Path) -> None:
    with pytest.raises(NotAvailable, match="docs/youtube-setup.md"):
        sign_in(tmp_path)
