"""Telegram message and callback handlers.

Implements commands, main menu actions, inline repo management,
and FSM dialogs for adding/editing repo URLs.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InputRichMessage,
    Message,
    ReplyKeyboardRemove,
)

from core.config import REPOS_PER_PAGE
from core.models import RepoEntry, atomic_update, get_user_settings, load_subscriptions
from github.checker import _send_release_notification, notify_admin
from github.github_api import (
    fetch_last_n_releases,
    fetch_latest_release,
    fetch_release_by_tag,
    fetch_repo_info,
)
from ui.i18n import _, every_locale
from ui.keyboards import (
    cancel_edit_keyboard,
    check_list_keyboard,
    confirmation_keyboard,
    main_menu_keyboard,
    repo_detail_keyboard,
    repo_list_keyboard,
)

if TYPE_CHECKING:
    from aiogram.fsm.context import FSMContext

router = Router()
logger = logging.getLogger(__name__)


class AddRepoStates(StatesGroup):
    """FSM states for adding and editing a repository URL."""

    waiting_for_add_url = State()
    waiting_for_edit_url = State()


# ---------------------------------------------------------------------------
# Helper utilities
# ---------------------------------------------------------------------------


def _user_repos(uid: int) -> list[RepoEntry]:
    """Return the list of repos for a given user (empty list if missing)."""
    subs = load_subscriptions()
    return subs.get("users", {}).get(uid, [])


async def _set_user_repos(uid: int, repos: list[RepoEntry]) -> None:
    """Replace the entire repo list for a user and persist (serialized)."""

    def _apply(subs: dict) -> None:
        if "users" not in subs:
            subs["users"] = {}
        subs["users"][uid] = repos

    await atomic_update(_apply)


def _parse_owner_repo(url: str) -> tuple[str, str] | None:
    """Extract owner and repo from a GitHub URL. Returns None if invalid."""
    prefix = "https://github.com/"
    if not url.startswith(prefix):
        return None
    parts = url[len(prefix) :].strip("/").split("/")
    if len(parts) >= 2:
        return parts[0], parts[1]
    return None


def _format_last_checked(iso_string: str) -> str:
    """Convert ISO timestamp to readable string, or 'never' if empty."""
    if not iso_string:
        return _("never")
    try:
        dt = datetime.strptime(iso_string, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        return dt.strftime("%Y.%m.%d %H:%M")
    except ValueError:
        return iso_string


async def _validate_and_add_repo(uid: int, url: str) -> str | None:
    """Validate the URL by fetching repo info and the latest release, then add it.

    Returns an error message string on failure, or None on success.
    Sets last_release_id immediately so that existing releases are not treated as new.
    """
    parsed = _parse_owner_repo(url)
    if not parsed:
        return _("Invalid link format. Use https://github.com/owner/repository")
    owner, repo = parsed
    try:
        info = await fetch_repo_info(owner, repo)
    except Exception:
        return _("Could not fetch repository info. Check the link or try again later.")
    full_name = info.get("full_name")
    if not full_name:
        return _("Unexpected API response. Try again.")

    # Fetch latest release to set the initial last_release_id (network, before lock)
    try:
        latest = await fetch_latest_release(owner, repo)
    except Exception:
        latest = None

    new_entry: RepoEntry = {
        "url": f"https://github.com/{full_name}",
        "name": full_name,
        "last_release_id": latest["id"] if latest else None,
        "cached_releases": [],
        "last_checked": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }

    duplicate = False

    def _apply(subs: dict) -> None:
        nonlocal duplicate
        user_repos = subs["users"].get(uid, [])
        # Duplicate check and append must be serialized to avoid lost updates
        if any(r["name"] == full_name for r in user_repos):
            duplicate = True
            return
        user_repos.append(new_entry)
        subs["users"][uid] = user_repos

    await atomic_update(_apply)
    if duplicate:
        return _("You are already tracking this repository.")
    return None


# ---------------------------------------------------------------------------
# Command: /start
# ---------------------------------------------------------------------------


@router.message(Command("start"))
async def cmd_start(message: Message) -> None:
    """Send a welcome message and the main menu."""
    await message.answer(
        _("Hi! I track GitHub releases 🚀\nUse the menu below to manage your subscriptions."),
        reply_markup=main_menu_keyboard(),
    )


# ---------------------------------------------------------------------------
# Command: /help
# ---------------------------------------------------------------------------


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    """Provide help information about the bot."""
    await message.answer(
        _("🤖 <b>GitHub Release Tracker</b> — a bot that tracks releases.\n\n")
        + _("📋 <b>My repositories</b> — view the tracked repositories.\n")
        + _("➕ <b>Add repository</b> — start tracking by link.\n")
        + _("⚙️ <b>Settings</b> — release translation (auto-translate and language), interface language.\n")
        + _("/add &lt;url&gt; — quickly add a repository by link, no dialog.\n")
        + _("/check — manual check for updates.\n")
        + _("/export — export the list of your repositories (as links).\n")
        + _("/help — this help."),
        parse_mode="HTML",
    )


# ---------------------------------------------------------------------------
# Command: /check
# ---------------------------------------------------------------------------


@router.message(Command("check"))
async def cmd_check(message: Message) -> None:
    """Show user's repos with last check times and check buttons (page 0)."""
    repos = _user_repos(message.from_user.id)
    if not repos:
        await message.answer(_("You have no tracked repositories. Add one via ➕."))
        return

    page = 0
    per_page = REPOS_PER_PAGE
    start_idx = page * per_page
    end_idx = start_idx + per_page
    page_repos = repos[start_idx:end_idx]

    text_lines = [_("<b>Manual check:</b>")]
    for repo in page_repos:
        last_str = _format_last_checked(repo.get("last_checked", ""))
        text_lines.append(f"• {repo['name']} — {last_str}")
    text = "\n".join(text_lines)

    await message.answer(
        text,
        reply_markup=check_list_keyboard(repos, page=page, per_page=per_page),
        parse_mode="HTML",
    )


# ---------------------------------------------------------------------------
# Command: /export
# ---------------------------------------------------------------------------


@router.message(Command("export"))
async def cmd_export(message: Message) -> None:
    """Send the user's tracked repos as a newline-separated list of URLs."""
    repos = _user_repos(message.from_user.id)
    if not repos:
        await message.answer(_("You have no tracked repositories."))
        return
    text = "\n".join(repo["url"] for repo in repos)
    await message.answer(text)


# ---------------------------------------------------------------------------
# Command: /add <url>
# ---------------------------------------------------------------------------


@router.message(Command("add"))
async def cmd_add(message: Message) -> None:
    """Add a GitHub repo directly by URL without the FSM dialog."""
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        await message.answer(_("Send a link: /add https://github.com/owner/repository"))
        return
    url = parts[1].strip()
    error = await _validate_and_add_repo(message.from_user.id, url)
    if error:
        await message.answer(error)
    else:
        await message.answer(_("✅ Repository added!"))


# ---------------------------------------------------------------------------
# check_single callback – manually refresh one repo
# ---------------------------------------------------------------------------


@router.callback_query(F.data.startswith("check_single:"))
async def handle_check_single(callback: CallbackQuery) -> None:
    """Fetch latest releases for a specific repo and show detail."""
    index_str = callback.data.split(":", 1)[1]
    index = int(index_str)
    uid = callback.from_user.id
    repos = _user_repos(uid)
    if index < 0 or index >= len(repos):
        await callback.answer(_("Invalid repository index."), show_alert=True)
        return
    repo = repos[index]
    owner, repo_name = repo["name"].split("/", 1)
    await callback.answer(_("Checking for updates…"))
    logger.info("User %d manually checking repository %s", uid, repo["name"])
    await callback.message.bot.send_chat_action(callback.message.chat.id, action="typing")
    try:
        latest = await fetch_latest_release(owner, repo_name)
        recent = await fetch_last_n_releases(owner, repo_name, 3)
    except Exception:
        await notify_admin(callback.message.bot, f"GitHub API fetch failed (manual check) for {repo['name']}")
        await callback.message.edit_text(_("❌ Could not check releases. Try again later."))
        return

    # Log whether a new release was found (before updating last_release_id)
    if latest:
        old_id = repo.get("last_release_id")
        if old_id is None or latest["id"] > old_id:
            logger.info("Manual check: new release found for %s (id=%d)", repo["name"], latest["id"])
        else:
            logger.info("Manual check: no new release for %s", repo["name"])

    # Update repo data (mutate inside the lock to avoid lost updates)
    new_last_id = latest["id"] if latest else repo.get("last_release_id")
    new_cached = [
        {
            "tag_name": r["tag_name"],
            "name": r["name"],
            "html_url": r["html_url"],
            "published_at": r["published_at"],
        }
        for r in recent
    ]
    new_last_checked = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _apply(subs: dict) -> None:
        user_repos = subs["users"].get(uid, [])
        if 0 <= index < len(user_repos):
            r = user_repos[index]
            r["last_release_id"] = new_last_id
            r["cached_releases"] = new_cached
            r["last_checked"] = new_last_checked

    await atomic_update(_apply)

    # Show the updated detail
    await show_repo_detail(callback, index)


# ---------------------------------------------------------------------------
# Main menu text buttons (persistent keyboard)
# ---------------------------------------------------------------------------


@router.message(F.text.in_(every_locale("📋 My repositories")))
async def show_my_repos(message: Message) -> None:
    """Display the list of tracked repositories with pagination."""
    repos = _user_repos(message.from_user.id)
    if not repos:
        await message.answer(_("You are not tracking any repositories yet. Tap ➕ Add repository to start."))
        return
    await message.answer(
        _("Your tracked repositories:"),
        reply_markup=repo_list_keyboard(repos, page=0, per_page=REPOS_PER_PAGE),
    )


@router.message(F.text.in_(every_locale("➕ Add repository")))
async def prompt_add_repo(message: Message, state: FSMContext) -> None:
    """Enter the FSM state to capture the new repo URL."""
    await state.set_state(AddRepoStates.waiting_for_add_url)
    await message.answer(
        _("Send a GitHub repository link (for example https://github.com/psf/requests)."),
        reply_markup=ReplyKeyboardRemove(),
    )


# ---------------------------------------------------------------------------
# FSM handler: receiving URL for addition
# ---------------------------------------------------------------------------


@router.message(AddRepoStates.waiting_for_add_url)
async def process_add_url(message: Message, state: FSMContext) -> None:
    """Validate the URL, add the repo, and return to the main menu."""
    url = message.text.strip()
    await message.bot.send_chat_action(message.chat.id, action="typing")
    error = await _validate_and_add_repo(message.from_user.id, url)
    if error:
        await message.answer(error)
        return  # keep the state for another try
    # Extract full_name from the validated URL for logging
    parsed = _parse_owner_repo(url)
    full_name = f"{parsed[0]}/{parsed[1]}" if parsed else url
    logger.info("User %d added repository: %s", message.from_user.id, full_name)
    await state.clear()
    await message.answer(_("✅ Repository added!"), reply_markup=main_menu_keyboard())


# ---------------------------------------------------------------------------
# Inline callback routing
# ---------------------------------------------------------------------------


@router.callback_query(F.data.startswith("repo:"))
async def handle_repo_action(callback: CallbackQuery, state: FSMContext) -> None:
    """Route repo inline actions (view, delete, edit)."""
    # Callback format: repo:<action>:<index>
    prefix, action, index_str = callback.data.split(":", 2)
    index = int(index_str)
    uid = callback.from_user.id
    repos = _user_repos(uid)
    if index < 0 or index >= len(repos):
        await callback.answer(_("Invalid repository index."), show_alert=True)
        return

    if action == "view":
        await show_repo_detail(callback, index)
    elif action == "delete":
        await show_delete_confirmation(callback, index)
    elif action == "edit":
        await start_edit_url(callback, state, index)
    else:
        await callback.answer(_("Unknown action."), show_alert=True)


@router.callback_query(F.data.startswith("toggle_prerelease:"))
async def handle_toggle_prerelease(callback: CallbackQuery) -> None:
    """Toggle per-repo pre-release notifications and re-render the detail view."""
    index_str = callback.data.split(":", 1)[1]
    index = int(index_str)
    uid = callback.from_user.id
    repos = _user_repos(uid)
    if index < 0 or index >= len(repos):
        await callback.answer(_("Invalid repository index."), show_alert=True)
        return
    repo = repos[index]
    repo["notify_prerelease"] = not repo.get("notify_prerelease", False)
    await _set_user_repos(uid, repos)
    await show_repo_detail(callback, index)


@router.callback_query(F.data.startswith("release_body:"))
async def handle_release_body(callback: CallbackQuery) -> None:
    """Fetch a single release by tag and show its body inline in the chat."""
    prefix, index_str, rel_idx_str = callback.data.split(":", 2)
    index = int(index_str)
    rel_idx = int(rel_idx_str)
    uid = callback.from_user.id
    repos = _user_repos(uid)
    if index < 0 or index >= len(repos):
        await callback.answer(_("Invalid repository index."), show_alert=True)
        return
    repo = repos[index]
    cached = repo.get("cached_releases", [])
    if rel_idx < 0 or rel_idx >= len(cached):
        await callback.answer(_("Invalid release index."), show_alert=True)
        return
    owner, repo_name = repo["name"].split("/", 1)
    tag = cached[rel_idx]["tag_name"]
    await callback.answer(_("Loading release…"))
    try:
        release = await fetch_release_by_tag(owner, repo_name, tag)
    except Exception:
        await notify_admin(callback.message.bot, f"GitHub API fetch failed (release body) for {repo['name']} {tag}")
        release = None
    if release is None:
        await callback.message.edit_text(_("❌ Could not load the release."))
        return
    await _send_release_notification(
        callback.message.bot,
        uid,
        repo["name"],
        release,
        header=_("📄 Release"),
        repo_index=index,
        settings=get_user_settings(load_subscriptions(), uid),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("confirm_delete:"))
async def confirm_delete(callback: CallbackQuery) -> None:
    """Delete a repo after user confirmation."""
    index_str = callback.data.split(":", 1)[1]
    index = int(index_str)
    uid = callback.from_user.id
    repos = _user_repos(uid)
    if index < 0 or index >= len(repos):
        await callback.answer(_("Invalid repository."), show_alert=True)
        return
    deleted_name = repos[index]["name"]

    def _apply(subs: dict) -> None:
        user_repos = subs["users"].get(uid, [])
        if 0 <= index < len(user_repos):
            del user_repos[index]

    await atomic_update(_apply)
    logger.info("User %d deleted repository: %s", uid, deleted_name)
    await callback.message.edit_text(_("🗑 Repository {name} deleted.").format(name=deleted_name))
    await callback.answer(_("{name} deleted.").format(name=deleted_name))


@router.callback_query(F.data == "cancel_delete")
async def cancel_delete(callback: CallbackQuery) -> None:
    """Cancel the deletion and show the repo list again (page 0)."""
    uid = callback.from_user.id
    repos = _user_repos(uid)
    await callback.message.edit_text(
        _("Your tracked repositories:"),
        reply_markup=repo_list_keyboard(repos, page=0, per_page=REPOS_PER_PAGE),
    )
    await callback.answer(_("Deletion cancelled."))


@router.callback_query(F.data == "cancel_edit")
async def cancel_edit(callback: CallbackQuery, state: FSMContext) -> None:
    """Cancel editing a repo URL and return to the repository list (page 0)."""
    await state.clear()
    uid = callback.from_user.id
    repos = _user_repos(uid)
    if not repos:
        await callback.message.edit_text(_("You are not tracking any repositories yet."))
        return
    await callback.message.edit_text(
        _("Your tracked repositories:"),
        reply_markup=repo_list_keyboard(repos, page=0, per_page=REPOS_PER_PAGE),
    )
    await callback.answer(_("Edit cancelled."))


# ---------------------------------------------------------------------------
# Delete flow
# ---------------------------------------------------------------------------


async def show_delete_confirmation(callback: CallbackQuery, index: int) -> None:
    """Prompt user to confirm deletion of a specific repo."""
    repos = _user_repos(callback.from_user.id)
    name = repos[index]["name"]
    await callback.message.edit_text(
        _("Are you sure you want to delete {name}?").format(name=name),
        reply_markup=confirmation_keyboard(index),
    )
    await callback.answer()


# ---------------------------------------------------------------------------
# Edit flow (change URL)
# ---------------------------------------------------------------------------


async def start_edit_url(callback: CallbackQuery, state: FSMContext, index: int) -> None:
    """Enter FSM state to edit a repository URL, with a cancel button."""
    await state.set_state(AddRepoStates.waiting_for_edit_url)
    # Store the index in FSM data
    await state.update_data(repo_index=index)
    repos = _user_repos(callback.from_user.id)
    name = repos[index]["name"]
    await callback.message.edit_text(
        _("Send a new link for <b>{name}</b>.\nCurrent link: {url}").format(name=name, url=repos[index]["url"]),
        parse_mode="HTML",
        reply_markup=cancel_edit_keyboard(),
    )
    await callback.answer()


@router.message(AddRepoStates.waiting_for_edit_url)
async def process_edit_url(message: Message, state: FSMContext) -> None:
    """Validate new URL, update the repo, and return to main menu."""
    uid = message.from_user.id
    data = await state.get_data()
    index = data.get("repo_index")
    if index is None:
        await message.answer(_("Something went wrong. Try again."))
        await state.clear()
        return

    url = message.text.strip()
    parsed = _parse_owner_repo(url)
    if not parsed:
        await message.answer(_("Invalid link. Try again."))
        return
    owner, repo_name = parsed
    try:
        info = await fetch_repo_info(owner, repo_name)
        full_name = info.get("full_name")
    except Exception:
        await notify_admin(message.bot, f"GitHub API fetch failed (edit URL) for {url}")
        await message.answer(_("Could not fetch repository info. Check the link."))
        return
    if not full_name:
        await message.answer(_("Unexpected API response. Try again."))
        return

    repos = _user_repos(uid)
    if index >= len(repos):
        await message.answer(_("The repository seems to have been deleted."))
        await state.clear()
        return

    # Ensure no duplicate (excluding the one being edited)
    if any(i != index and r["name"] == full_name for i, r in enumerate(repos)):
        await message.answer(_("You are already tracking this repository."))
        return

    old_name = repos[index]["name"]
    # Set last_release_id to the current latest release so an already-known
    # release is not reported as new. Fetch may fail or repo may have no
    # releases -> fall back to None (same as before).
    try:
        latest = await fetch_latest_release(owner, repo_name)
    except Exception:
        latest = None
    new_last_id = latest["id"] if latest else None
    new_last_checked = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _apply(subs: dict) -> None:
        user_repos = subs["users"].get(uid, [])
        if 0 <= index < len(user_repos):
            r = user_repos[index]
            r["url"] = f"https://github.com/{full_name}"
            r["name"] = full_name
            r["last_release_id"] = new_last_id
            r["cached_releases"] = []  # old cache belongs to the old URL
            r["last_checked"] = new_last_checked

    await atomic_update(_apply)
    logger.info("User %d updated repository URL: %s -> %s", uid, old_name, full_name)
    await state.clear()
    await message.answer(_("✅ Repository updated!"), reply_markup=main_menu_keyboard())


# ---------------------------------------------------------------------------
# Releases action – show last 3 releases
# ---------------------------------------------------------------------------


# New function to display repo detail (replaces old show_recent_releases)
async def show_repo_detail(callback: CallbackQuery, index: int) -> None:
    """Display detailed view for a repository using cached release data (no API call).

    If cache is empty, falls back to fetching fresh data.
    """
    repos = _user_repos(callback.from_user.id)
    if index >= len(repos):
        await callback.answer(_("Repository not found."), show_alert=True)
        return
    repo = repos[index]
    cached = repo.get("cached_releases", [])

    # If cache is missing (e.g., just added and checker hasn't run yet), fetch once
    if not cached:
        owner, repo_name = repo["name"].split("/", 1)
        await callback.answer(_("Loading info…"))
        try:
            releases = await fetch_last_n_releases(owner, repo_name, 3)
        except Exception:
            await notify_admin(callback.message.bot, f"GitHub API fetch failed (repo detail) for {repo['name']}")
            await callback.message.edit_text(_("❌ Could not load releases. Try again later."))
            return
        # Update the repo's cache immediately (mutate inside the lock)
        new_cached = [
            {
                "tag_name": r["tag_name"],
                "name": r["name"],
                "html_url": r["html_url"],
                "published_at": r["published_at"],
            }
            for r in releases
        ]
        uid = callback.from_user.id

        def _apply(subs: dict) -> None:
            user_repos = subs["users"].get(uid, [])
            if 0 <= index < len(user_repos):
                user_repos[index]["cached_releases"] = new_cached

        await atomic_update(_apply)
    else:
        releases = cached  # use the cached list directly
        await callback.answer()

    # Build Rich HTML for the detail view.
    paragraphs = [f"<b>{repo['name']}</b><br>{repo['url']}"]
    if releases:
        rel_lines = [_("<b>Latest releases:</b>")]
        for rel in releases:
            date_str = ""
            if rel.get("published_at"):
                try:
                    dt = datetime.strptime(rel["published_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                    date_str = dt.strftime("%Y.%m.%d")
                except ValueError:
                    date_str = rel["published_at"]
            line = f'• <a href="{rel["html_url"]}">{rel["tag_name"]}</a>'
            if rel.get("name") != rel["tag_name"]:
                line += f" - {rel['name']}"
            if date_str:
                line += f" ({date_str})"
            rel_lines.append(line)
        paragraphs.append("<br>".join(rel_lines))
    else:
        paragraphs.append(_("No releases found."))

    last_line = _format_last_checked(repo.get("last_checked", ""))
    paragraphs.append(_("<i>Last check: {when}</i>").format(when=last_line))
    rich_html = "<br><br>".join(paragraphs)

    await callback.message.edit_text(
        rich_message=InputRichMessage(html=rich_html),
        reply_markup=repo_detail_keyboard(index, repo.get("notify_prerelease", False), releases),
    )


# Handler for "back to list" button
@router.callback_query(F.data == "repo_list_back")
async def back_to_repo_list(callback: CallbackQuery) -> None:
    """Return to the repository list message (page 0)."""
    uid = callback.from_user.id
    repos = _user_repos(uid)
    if not repos:
        await callback.message.edit_text(_("You are not tracking any repositories yet."))
        return
    await callback.message.edit_text(
        _("Your tracked repositories:"),
        reply_markup=repo_list_keyboard(repos, page=0, per_page=REPOS_PER_PAGE),
    )
    await callback.answer()


# ---------------------------------------------------------------------------
# Pagination handlers
# ---------------------------------------------------------------------------


@router.callback_query(F.data.startswith("repo_page:prev:"))
async def repo_page_prev(callback: CallbackQuery) -> None:
    """Go to the previous page of the repo list."""
    page_str = callback.data.split(":")[2]
    page = int(page_str)
    uid = callback.from_user.id
    repos = _user_repos(uid)
    new_page = max(0, page - 1)
    await callback.message.edit_text(
        _("Your tracked repositories:"),
        reply_markup=repo_list_keyboard(repos, page=new_page, per_page=REPOS_PER_PAGE),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("repo_page:next:"))
async def repo_page_next(callback: CallbackQuery) -> None:
    """Go to the next page of the repo list."""
    page_str = callback.data.split(":")[2]
    page = int(page_str)
    uid = callback.from_user.id
    repos = _user_repos(uid)
    total_pages = (len(repos) + REPOS_PER_PAGE - 1) // REPOS_PER_PAGE
    new_page = min(total_pages - 1, page + 1)
    await callback.message.edit_text(
        _("Your tracked repositories:"),
        reply_markup=repo_list_keyboard(repos, page=new_page, per_page=REPOS_PER_PAGE),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("check_page:prev:"))
async def check_page_prev(callback: CallbackQuery) -> None:
    """Go to the previous page of the /check list."""
    page_str = callback.data.split(":")[2]
    page = int(page_str)
    uid = callback.from_user.id
    repos = _user_repos(uid)
    per_page = REPOS_PER_PAGE
    new_page = max(0, page - 1)

    start_idx = new_page * per_page
    end_idx = start_idx + per_page
    page_repos = repos[start_idx:end_idx]

    text_lines = [_("<b>Manual check:</b>")]
    for repo in page_repos:
        last_str = _format_last_checked(repo.get("last_checked", ""))
        text_lines.append(f"• {repo['name']} — {last_str}")
    text = "\n".join(text_lines)

    await callback.message.edit_text(
        text,
        reply_markup=check_list_keyboard(repos, page=new_page, per_page=per_page),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("check_page:next:"))
async def check_page_next(callback: CallbackQuery) -> None:
    """Go to the next page of the /check list."""
    page_str = callback.data.split(":")[2]
    page = int(page_str)
    uid = callback.from_user.id
    repos = _user_repos(uid)
    per_page = REPOS_PER_PAGE
    total_pages = (len(repos) + per_page - 1) // per_page
    new_page = min(total_pages - 1, page + 1)

    start_idx = new_page * per_page
    end_idx = start_idx + per_page
    page_repos = repos[start_idx:end_idx]

    text_lines = [_("<b>Manual check:</b>")]
    for repo in page_repos:
        last_str = _format_last_checked(repo.get("last_checked", ""))
        text_lines.append(f"• {repo['name']} — {last_str}")
    text = "\n".join(text_lines)

    await callback.message.edit_text(
        text,
        reply_markup=check_list_keyboard(repos, page=new_page, per_page=per_page),
        parse_mode="HTML",
    )
    await callback.answer()
