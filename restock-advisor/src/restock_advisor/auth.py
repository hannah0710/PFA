"""Attended login: open a real browser, let the human log in, take the token.

Login requires an image verification code, so this can never be unattended. That
constraint is also what keeps this module simple — the token is read from the
logged-in page, held in memory for the run, and never written to disk. There is
no token cache, no expiry probe, and no re-login path: if the token is stale you
just run the command again.

This module never fills the username, password, or verification-code fields. The
human types those into a real browser window.
"""

import time

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from restock_advisor.config import (
    IDENTITY_KEY,
    LOGIN_TIMEOUT_SECONDS,
    LOGIN_URL,
)


class LoginAborted(RuntimeError):
    """The browser closed, or the timeout elapsed, before a token appeared."""


def get_token(timeout_seconds: int = LOGIN_TIMEOUT_SECONDS) -> str:
    """Open a browser at the login page and return the identity token.

    Blocks until the user finishes logging in and the SPA writes its identity
    token to localStorage.
    """
    with sync_playwright() as p:
        # channel="chrome" drives the Chrome already installed on this machine,
        # so there's no bundled-browser download to manage. No user_data_dir:
        # the context is ephemeral, so nothing about the session is persisted.
        browser = p.chromium.launch(channel="chrome", headless=False)
        try:
            page = browser.new_page()
            page.goto(LOGIN_URL)
            print(
                "A browser window is open. Log in there "
                f"(waiting up to {timeout_seconds // 60} min)…",
                flush=True,
            )
            token = _poll_for_token(page, timeout_seconds)
        except PlaywrightError as exc:
            # Closing the window mid-wait surfaces here as a transport error.
            raise LoginAborted(
                "The browser closed before login finished. Run the command again."
            ) from exc
        finally:
            try:
                browser.close()
            except PlaywrightError:
                pass

    print("Logged in.", flush=True)
    return token


def _poll_for_token(page, timeout_seconds: int) -> str:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        token = page.evaluate(
            f"() => window.localStorage.getItem({IDENTITY_KEY!r})"
        )
        # The SPA writes the literal string "undefined" in some paths; its own
        # identity() getter treats that as empty, so we do too.
        if token and token != "undefined":
            return token
        page.wait_for_timeout(500)

    raise LoginAborted(
        f"No login detected within {timeout_seconds} seconds. Run the command again."
    )
