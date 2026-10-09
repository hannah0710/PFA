"""Login for restock: the platform's shared attended login.

One token per server process serves every tool (integrations/pfa/auth.py):
logging in for a fulfillment pull also covers a restock pull, and the other
way round. Never written to disk.
"""

from pfa_tools.integrations.pfa.auth import LoginAborted, tokens

__all__ = ["LoginAborted", "get_token", "forget_token"]


def get_token() -> str:
    return tokens.get()


def forget_token() -> None:
    tokens.forget()
