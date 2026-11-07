"""The language a page asked for: Chinese (the default) or English.

The frontend sends its choice with every call (an `X-Lang` header, or
`?lang=` on a download link); `LangMiddleware` puts it in a context variable
for the request, and whatever words a response — labels, notes, warnings,
an Excel export — picks its text with `tr(zh, en)`. A background job keeps
the language of the request that started it (see core/jobs.py).

Data from biz.pfa.com (product, customer and staff names) passes through as is.
"""

import re
from contextvars import ContextVar

ZH = "zh"
EN = "en"

_lang: ContextVar[str] = ContextVar("pfa_lang", default=ZH)


def lang() -> str:
    return _lang.get()


def set_lang(value: str) -> None:
    _lang.set(EN if value == EN else ZH)


def is_en() -> bool:
    return _lang.get() == EN


def tr(zh: str, en: str) -> str:
    """The text in the request's language."""
    return en if _lang.get() == EN else zh


class LangMiddleware:
    """Reads the page's language off each request (plain ASGI, so the value
    is set in the same context the endpoint runs in)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            value = ""
            for k, v in scope.get("headers") or []:
                if k == b"x-lang":
                    value = v.decode("latin-1")
            for part in (scope.get("query_string") or b"").decode("latin-1").split("&"):
                if part.startswith("lang="):
                    value = part[5:]
            token = _lang.set(EN if value == EN else ZH)
            try:
                await self.app(scope, receive, send)
            finally:
                _lang.reset(token)
            return
        await self.app(scope, receive, send)


def saved(text: str, templates) -> str:
    """A message saved in Chinese with a pulled run (a warning, say), in the
    request's language. `templates` are (zh, en) pairs with `{}` for the
    parts filled in; a message matching none passes through as saved."""
    if not is_en():
        return text
    for zh, en in templates:
        pattern = "(.*?)".join(re.escape(part) for part in zh.split("{}"))
        m = re.fullmatch(pattern, text, re.S)
        if m:
            return en.format(*m.groups())
    return text


#: Units the settings pages show next to a number.
UNITS_EN = {
    "天": "days", "个": "", "柜": "containers", "件": "pcs", "箱": "cases", "小时": "hours", "周": "weeks",
    "件/天": "pcs/day", "× 7 日日均": "× 7-day avg", "名": "",
}


def field(meta: dict) -> dict:
    """A settings field's words (label, help, group, unit, choices) in the
    request's language. Each settings module keeps the English beside the
    Chinese as label_en / help_en / group_en / choices_en."""
    out = {k: v for k, v in meta.items() if not k.endswith("_en")}
    if is_en():
        for k in ("label", "help", "group", "choices"):
            if meta.get(f"{k}_en"):
                out[k] = meta[f"{k}_en"]
        if out.get("unit"):
            out["unit"] = UNITS_EN.get(out["unit"], out["unit"])
    return out
