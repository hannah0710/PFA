"""Attended login: open a real browser, let the person log in, take the token.

Login has an image verification code, so this can never be unattended. This
module never fills the username, password or code fields — the person types
those into a real Chrome window. The token is read from the logged-in page
(`localStorage.ide`) and held in this process's memory only: never written to
disk, gone when the server stops. (Same approach as restock-advisor/auth.py.)
"""

import threading
import time
from typing import Optional

from pfa_tools.integrations.pfa.endpoints import IDENTITY_KEY, LOGIN_TIMEOUT_SECONDS, LOGIN_URL


class LoginAborted(RuntimeError):
    """The browser closed, or the timeout passed, before a token appeared."""


def login(timeout_seconds: int = LOGIN_TIMEOUT_SECONDS) -> str:
    """Open Chrome at the login page; block until the person has logged in."""
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        # channel="chrome": the Chrome already on this machine. No
        # user_data_dir, so nothing about the session is kept.
        browser = p.chromium.launch(channel="chrome", headless=False)
        try:
            page = browser.new_page()
            page.goto(LOGIN_URL)
            return _poll_for_token(page, timeout_seconds)
        except PlaywrightError as exc:
            raise LoginAborted("登录窗口在登录完成前被关掉了，请重新拉取。") from exc
        finally:
            try:
                browser.close()
            except PlaywrightError:
                pass


def _poll_for_token(page, timeout_seconds: int) -> str:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        token = page.evaluate(f"() => window.localStorage.getItem({IDENTITY_KEY!r})")
        # The SPA writes the literal "undefined" on some paths; treat it as empty.
        if token and token != "undefined":
            return token
        page.wait_for_timeout(500)
    raise LoginAborted(f"{timeout_seconds // 60} 分钟内没有完成登录，请重新拉取。")


class TokenStore:
    """The current token, shared by every pull in this process."""

    def __init__(self) -> None:
        self._token: Optional[str] = None
        self._lock = threading.Lock()

    def get(self) -> str:
        """The token, logging in first if there isn't one."""
        with self._lock:
            if not self._token:
                self._token = login()
            return self._token

    def replace(self, token: str) -> None:
        """A new token for the same login (after a company switch, which
        invalidates the old one)."""
        with self._lock:
            self._token = token

    def forget(self) -> None:
        """Drop a token the server rejected, so the next pull logs in again."""
        with self._lock:
            self._token = None

    @property
    def logged_in(self) -> bool:
        return bool(self._token)


tokens = TokenStore()
