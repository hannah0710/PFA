"""Attended login to my168.com: open Chrome at the login page, let the person
log in, take the session from its cookies.

The site keeps its token in the `ide` cookie (and the company in `area`), and
sends both as request headers. This module never fills in the login form, and
the token lives only in this process's memory — never written to disk, gone
when the server stops (same approach as integrations/pfa/auth.py).
"""

import threading
import time
from dataclasses import dataclass
from typing import Optional

LOGIN_URL = "https://www.my168.com/login"
SITE = "https://www.my168.com"
LOGIN_TIMEOUT_SECONDS = 300


class LoginAborted(RuntimeError):
    """The browser closed, or the timeout passed, before a session appeared."""


@dataclass(frozen=True)
class Session:
    token: str
    area: str


def _session_from(cookies: list[dict]) -> Optional[Session]:
    jar = {c.get("name"): c.get("value") or "" for c in cookies}
    token = jar.get("ide", "")
    # An anonymous visit carries an empty or short ide; a login's is long.
    if len(token) < 40:
        return None
    return Session(token=token, area=jar.get("area", ""))


def login(timeout_seconds: int = LOGIN_TIMEOUT_SECONDS) -> Session:
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=False)
        try:
            context = browser.new_context()
            page = context.new_page()
            page.goto(LOGIN_URL)
            deadline = time.monotonic() + timeout_seconds
            while time.monotonic() < deadline:
                session = _session_from(context.cookies(SITE))
                if session and "/login" not in page.url:
                    return session
                page.wait_for_timeout(700)
            raise LoginAborted(f"{timeout_seconds // 60} 分钟内没有完成 my168 登录，请重新拉取。")
        except PlaywrightError as exc:
            raise LoginAborted("my168 登录窗口在登录完成前被关掉了，请重新拉取。") from exc
        finally:
            try:
                browser.close()
            except PlaywrightError:
                pass


class SessionStore:
    def __init__(self) -> None:
        self._session: Optional[Session] = None
        self._lock = threading.Lock()

    def get(self) -> Session:
        with self._lock:
            if self._session is None:
                self._session = login()
            return self._session

    def forget(self) -> None:
        with self._lock:
            self._session = None

    @property
    def logged_in(self) -> bool:
        return self._session is not None


sessions = SessionStore()
