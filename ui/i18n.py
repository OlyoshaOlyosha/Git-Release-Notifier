"""Interface localization on top of aiogram's built-in gettext i18n.

English source strings (msgids) live in the code. Translations are gettext
catalogs under ``locales/<lang>/LC_MESSAGES/messages.{po,mo}``. Each user's
interface language is stored in subscriptions.json (``ui_lang``) and applied
per update by ``UserI18nMiddleware``.

Workflow after changing or adding strings:
    pybabel extract -F babel.cfg -k _ -o locales/messages.pot .
    pybabel update -d locales -D messages -i locales/messages.pot
    pybabel compile -d locales -D messages
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from babel import Locale
from aiogram.utils.i18n import I18n, I18nMiddleware

from core.config import DEFAULT_UI_LANG
from core.models import get_user_settings, load_subscriptions

if TYPE_CHECKING:
    from aiogram.types import TelegramObject

i18n = I18n(path=Path(__file__).resolve().parent.parent / "locales", default_locale=DEFAULT_UI_LANG)
_ = i18n.gettext


def every_locale(msgid: str) -> frozenset[str]:
    """The msgid in every interface language, for text filters on menu buttons."""
    return frozenset({msgid, *(i18n.gettext(msgid, locale=loc) for loc in i18n.available_locales)})


def available_ui_languages() -> dict[str, str]:
    """Available interface languages as {code: native name}, e.g. {"en": "English", "ru": "Русский"}."""
    codes = ("en", *i18n.available_locales)
    return {code: Locale.parse(code).languages[code].capitalize() for code in codes}


class UserI18nMiddleware(I18nMiddleware):
    """Pick the interface language from the user's saved settings."""

    async def get_locale(self, event: TelegramObject, data: dict[str, Any]) -> str:
        user = data.get("event_from_user")
        if user is None:
            return DEFAULT_UI_LANG
        return get_user_settings(load_subscriptions(), user.id)["ui_lang"]
