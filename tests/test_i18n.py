"""Tests for ui.i18n and ui.lang_codes: catalogs, per-user locale, language names."""

import gettext as gettext_module
import io
from datetime import UTC, datetime
from pathlib import Path

from aiogram import Bot, Dispatcher, F, Router
from aiogram.types import Chat, Message, Update, User
from babel.messages.extract import extract
from babel.messages.pofile import read_po

from conftest import FakeUser
from core.models import load_subscriptions, save_subscriptions
from ui.i18n import UserI18nMiddleware, _, available_ui_languages, every_locale, i18n
from ui.lang_codes import codes_overview, language_name, normalize_lang

ROOT = Path(__file__).resolve().parent.parent
PO = ROOT / "locales" / "ru" / "LC_MESSAGES" / "messages.po"
MO = ROOT / "locales" / "ru" / "LC_MESSAGES" / "messages.mo"

# ---------------------------------------------------------------------------
# Catalogs
# ---------------------------------------------------------------------------


def _source_msgids() -> set[str]:
    """Every string passed to _() in the bot's own packages (same rule as babel.cfg)."""
    found = set()
    for folder in ("ui", "github"):
        for path in (ROOT / folder).glob("*.py"):
            for _lineno, msgid, _comments, _context in extract(
                "python", io.BytesIO(path.read_bytes()), keywords={"_": None}, options={"encoding": "utf-8"}
            ):
                if msgid:
                    found.add(msgid)
    return found


def _po_catalog():
    with PO.open("rb") as f:
        catalog = read_po(f, locale="ru")
    return {m.id: m.string for m in catalog if m.id}


def test_every_source_string_is_translated_to_russian():
    catalog = _po_catalog()
    untranslated = sorted(s for s in _source_msgids() if not catalog.get(s))
    assert not untranslated, f"Add Russian translations for: {untranslated}"


def test_no_stale_translations():
    assert not set(_po_catalog()) - _source_msgids(), "The Russian catalog has strings no longer used"


def test_compiled_catalog_is_up_to_date():
    """aiogram loads only the .mo; a .po edited without `pybabel compile` would silently not apply."""
    with MO.open("rb") as f:
        compiled = gettext_module.GNUTranslations(f)
    po = _po_catalog()
    stale = sorted(s for s in po if compiled._catalog.get(s) != po[s])
    assert not stale, f"Run `pybabel compile -d locales -D messages`; stale: {stale}"


# ---------------------------------------------------------------------------
# Translation helpers
# ---------------------------------------------------------------------------


def test_english_is_the_default_and_needs_no_catalog():
    assert i18n.default_locale == "en"
    assert i18n.available_locales == ("ru",)
    # Outside any update context (e.g. tests, background jobs) the msgid is returned as is.
    assert _("never") == "never"


def test_translate_under_russian_locale():
    with i18n.use_locale("ru"):
        assert _("⚙️ Settings") == "⚙️ Настройки"
        assert _("🗑 Repository {name} deleted.").format(name="o/r") == "🗑 Репозиторий o/r удалён."
    assert _("⚙️ Settings") == "⚙️ Settings"


def test_translate_with_explicit_locale():
    assert i18n.gettext("🚀 New release", locale="ru") == "🚀 Новый релиз"
    assert i18n.gettext("🚀 New release", locale="de") == "🚀 New release"


def test_every_locale_lists_all_button_labels():
    assert every_locale("⚙️ Settings") == {"⚙️ Settings", "⚙️ Настройки"}


def test_available_ui_languages_are_named_in_their_own_language():
    assert available_ui_languages() == {"en": "English", "ru": "Русский"}


# ---------------------------------------------------------------------------
# Middleware
# ---------------------------------------------------------------------------


async def test_middleware_sets_the_users_locale(tmp_subs):
    save_subscriptions({"users": {7: []}, "settings": {7: {"ui_lang": "ru"}}})
    seen = []

    async def handler(event, data):
        seen.append(_("⚙️ Settings"))

    middleware = UserI18nMiddleware(i18n)
    await middleware(handler, "event", {"event_from_user": FakeUser(7)})
    await middleware(handler, "event", {"event_from_user": FakeUser(8)})
    await middleware(handler, "event", {})
    assert seen == ["⚙️ Настройки", "⚙️ Settings", "⚙️ Settings"]
    # The locale does not leak out of an update.
    assert _("⚙️ Settings") == "⚙️ Settings"


async def test_settings_file_is_read_per_update(tmp_subs):
    """A language switch must apply to the very next update, without a restart."""
    save_subscriptions({"users": {7: []}})
    middleware = UserI18nMiddleware(i18n)

    async def locale():
        return await middleware.get_locale(object(), {"event_from_user": FakeUser(7)})

    assert await locale() == "en"
    subs = load_subscriptions()
    subs["settings"] = {7: {"ui_lang": "ru"}}
    save_subscriptions(subs)
    assert await locale() == "ru"


# ---------------------------------------------------------------------------
# Translation language codes (ui/lang_codes.py)
# ---------------------------------------------------------------------------


def test_language_names_follow_the_interface_language():
    assert normalize_lang("EN") == "en"
    assert normalize_lang("xx") is None
    assert language_name("en", "ru") == "Английский"
    assert language_name("en", "en") == "English"
    assert language_name("bho", "ru") == "Бходжпури"
    # Codes Babel does not know come from the fallback table.
    assert language_name("zh-CN", "en") == "Chinese (Simplified)"
    assert language_name("zh-TW", "ru") == "китайский (традиционный)"


def test_codes_overview_is_localized():
    assert "<code>en</code> — Английский" in codes_overview("ru")
    assert "<code>en</code> — English" in codes_overview("en")


# ---------------------------------------------------------------------------
# End to end through the real dispatcher (middleware on the root, handler in a child router)
# ---------------------------------------------------------------------------


def _message(uid: int, text: str) -> Update:
    user = User(id=uid, is_bot=False, first_name="Tester")
    chat = Chat(id=uid, type="private")
    message = Message(message_id=1, date=datetime.now(tz=UTC), chat=chat, from_user=user, text=text)
    return Update(update_id=1, message=message)


async def test_middleware_on_the_root_reaches_child_routers(tmp_subs):
    save_subscriptions({"users": {7: []}, "settings": {7: {"ui_lang": "ru"}}})
    seen = []

    async def handler(message: Message) -> None:
        seen.append((i18n.current_locale, _("⚙️ Settings")))

    router = Router()
    router.message.register(handler, F.text == "hi")
    dp = Dispatcher()
    dp.include_router(router)
    UserI18nMiddleware(i18n).setup(dp)

    # A real Bot with a dummy token: feed_update only reads its id, nothing is sent.
    bot = Bot(token="123456:TEST")
    await dp.feed_update(bot, _message(7, "hi"))
    await dp.feed_update(bot, _message(8, "hi"))
    assert seen == [("ru", "⚙️ Настройки"), ("en", "⚙️ Settings")]
