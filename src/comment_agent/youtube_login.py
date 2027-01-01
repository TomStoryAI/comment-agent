"""Signs in to YouTube. The owner does that in the browser, on a page from Google."""

# Google's packages do not say which types they use.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false

from pathlib import Path

from google.auth.exceptions import GoogleAuthError, RefreshError
from google.auth.transport.requests import AuthorizedSession, Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow, WSGITimeoutError
from oauthlib.oauth2 import OAuth2Error

from comment_agent.video_platform import NotAvailable

# The smallest permission that can read all comments of a channel and answer them.
SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl"]
SECONDS_TO_SIGN_IN = 300


def sign_in(private: Path) -> AuthorizedSession:
    """Uses the login from last time, or asks for a new one. Both files stay in the private folder."""
    token_file = private / "youtube-token.json"
    credentials = _from_last_time(token_file)
    if credentials is None:
        credentials = _ask_in_the_browser(private / "youtube-client.json")
        token_file.write_text(credentials.to_json(), encoding="utf8")
    return AuthorizedSession(credentials)


def _from_last_time(token_file: Path) -> Credentials | None:
    try:
        credentials = Credentials.from_authorized_user_file(token_file, SCOPES)
        # Shows right away whether Google still accepts it.
        credentials.refresh(Request())
    except FileNotFoundError, ValueError, RefreshError:
        return None
    except GoogleAuthError as problem:
        raise NotAvailable("Google cannot be reached.") from problem
    return credentials


def _ask_in_the_browser(client_file: Path) -> Credentials:
    if not client_file.exists():
        raise NotAvailable(f"{client_file} is missing. docs/youtube-setup.md says how to get it.")
    try:
        flow = InstalledAppFlow.from_client_secrets_file(client_file, SCOPES)
    except ValueError as problem:
        raise NotAvailable(f"{client_file} is not the file for a desktop app from Google.") from problem
    try:
        # The browser brings Google's answer to this address, on any free port.
        credentials = flow.run_local_server(host="127.0.0.1", port=0, timeout_seconds=SECONDS_TO_SIGN_IN)
    except (OAuth2Error, WSGITimeoutError) as problem:
        raise NotAvailable("The sign-in was not finished.") from problem
    # The package can also sign in to other companies. Our file asks for Google.
    assert isinstance(credentials, Credentials)
    return credentials
