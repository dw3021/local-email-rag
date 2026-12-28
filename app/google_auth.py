"""Desktop OAuth consent and per-user, Windows-protected refresh credentials."""
import json
from pathlib import Path

from google.auth.transport.requests import AuthorizedSession
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
import win32crypt

SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
TOKEN = "https://oauth2.googleapis.com/token"


class GmailError(Exception):
    """Messages suitable for display without leaking tokens or mail."""


def desktop_flow(path):
    if path.resolve().is_relative_to(Path(__file__).resolve().parents[1]):
        raise GmailError("Keep the OAuth client file outside the repository.")
    config = json.loads(path.read_text(encoding="utf-8-sig")).get("installed", {})
    if (not config.get("client_id", "").endswith(".apps.googleusercontent.com")
            or not config.get("client_secret") or config.get("token_uri") != TOKEN
            or config.get("auth_uri") not in {"https://accounts.google.com/o/oauth2/auth",
                                              "https://accounts.google.com/o/oauth2/v2/auth"}):
        raise GmailError("Use a Google Desktop app OAuth client JSON file.")
    # Only allow Google's own endpoints. Never accept URLs from a saved token.
    installed = {k: config[k] for k in ("client_id", "client_secret", "auth_uri", "token_uri")}
    return InstalledAppFlow.from_client_config(
        {"installed": installed}, scopes=[SCOPE], autogenerate_code_verifier=True)


def authorize(path, address):
    flow = desktop_flow(path)
    credentials = flow.run_local_server(
        host="127.0.0.1", port=0, timeout_seconds=240, authorization_prompt_message=None,
        login_hint=address, prompt="select_account consent", access_type="offline",
        success_message="Return to the local app to check the sign-in result.")
    granted = credentials.granted_scopes or credentials.scopes
    if set(granted or []) != {SCOPE} or not credentials.refresh_token:
        raise GmailError("A fresh Gmail read-only grant with offline access is required.")
    return credentials


def seal(credentials, owner, address):
    # Persist no access token. The next invocation obtains a new one.
    fields = {k: getattr(credentials, k) for k in ("client_id", "client_secret", "refresh_token")}
    entropy = f"{owner}/{address}".encode()
    return win32crypt.CryptProtectData(json.dumps(fields).encode(), "Gmail read-only",
                                       entropy, None, None, 1)


def unseal(blob, owner, address):
    entropy = f"{owner}/{address}".encode()
    data = win32crypt.CryptUnprotectData(bytes(blob), entropy, None, None, 1)[1]
    return Credentials(None, token_uri=TOKEN, scopes=[SCOPE], **json.loads(data))


def session(credentials):
    return AuthorizedSession(credentials, refresh_timeout=30)
