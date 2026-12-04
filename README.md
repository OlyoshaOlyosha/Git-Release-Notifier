# Git-Release-Notifier 🤖

**English** | [Русский](README.ru.md)

Telegram bot that tracks new GitHub releases.  
It automatically checks the repositories you add and sends a notification for every new release.

The interface is available in **English** (default) and **Russian**; each user switches it in the bot's settings.

## Features

- Add public GitHub repositories by URL
- View the last three releases of each repository
- Automatic hourly check (configurable) with instant notifications about new releases
- Automatic release translation: a "🌐 Translate" button under every release, plus optional auto-translate in settings
- Interface in English or Russian, switched per user in the settings menu
- Manual check of your repositories with `/check`
- Convenient list management: edit the URL, delete, pagination
- Subscriptions stored persistently in a JSON file
- Log rotation with a size limit
- Optional GitHub token to raise API limits and access private repositories

## Prerequisites

- **Python 3.11** or newer
- Installed packages: `aiogram`, `aiohttp`, `Babel`, `python-dotenv`, `tg-rich-converter` (see `requirements.txt`)
- **Telegram Bot Token**, obtained from [@BotFather](https://t.me/BotFather)

## Quick start

1. Clone the repository and go to the project folder:
   ```bash
   git clone <repository-url>
   cd Git-Release-Notifier
   ```

2. Install the dependencies:
   ```bash
   pip install -r requirements.txt
   ```

3. Create a `.env` file in the project root with the bot token and, optionally, a GitHub token:
   ```
   BOT_TOKEN=123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11
   GITHUB_TOKEN=ghp_yourGitHubTokenHere
   ```
   `GITHUB_TOKEN` is optional. Without it the bot works within the 60 requests/hour GitHub API limit.

4. Start the bot:
   ```bash
   python main.py
   ```

The bot starts polling the Telegram servers. Press `Ctrl+C` to stop — background tasks shut down gracefully.

## Configuration

All settings live in `core/config.py`. The main ones:

| Parameter               | Default              | Description                                                                                     |
|-------------------------|----------------------|-------------------------------------------------------------------------------------------------|
| `BOT_TOKEN`             | (empty)              | Telegram bot token. **Required**, read from `.env`                                             |
| `GITHUB_TOKEN`          | (empty)              | Personal GitHub token. Raises the limit to 5000 requests/hour and gives access to private repositories (given the token has the rights). Set in `.env` |
| `TARGET_LANG`           | `ru`                 | Default translation language for new users (free Google translator, no key). Auto-translate is off by default for every user and is enabled in the bot's ⚙️ Settings. Set in `.env` |
| `SUBSCRIPTIONS_FILE`    | `subscriptions.json` | File that stores user subscriptions                                                            |
| `CHECK_INTERVAL_SEC`    | `3600`               | Interval (in seconds) of a full background check cycle over all repositories (1 hour)          |
| `API_DELAY_SEC`         | `3.0`                | Delay between GitHub API requests to respect the limits (seconds)                               |
| `REPOS_PER_PAGE`        | `10`                 | Number of repositories per page in the list                                                    |
| `LOG_DIR`               | `logs`               | Log folder                                                                                      |
| `LOG_FILE`              | `bot.log`            | Log file name                                                                                   |
| `LOG_MAX_BYTES`         | `5 * 1024 * 1024`    | Maximum size of a single log file (5 MB)                                                        |
| `LOG_BACKUP_COUNT`      | `3`                  | Number of rotated backups                                                                       |

### Release translation

Every release has a **🌐 Translate** button underneath — the translation
loads on press, and the same button turns into **🌐 Show original**. In the
**⚙️ Settings** menu you can enable auto-translate (releases arrive already
translated) and pick a language: presets ru/en/de/es/fr or any custom code (for
example `de-AT`). Settings are stored per user.

### Interface language

The interface is English by default. In the **⚙️ Settings** menu the last row
switches it per user; the setting is saved and applies to menus, buttons,
messages and release notifications from the next message on. The names of the
languages you can translate releases into are shown in your interface language.

> To change the values, edit the constants in `core/config.py`.  
> Overriding them through environment variables (other than the tokens) is not supported.

## Usage

Once started, the bot waits for commands and button presses in Telegram.

### Main commands

- `/start` – welcome message and main menu.
- `/help` – brief overview of the features.
- `/check` – manual check of all your repositories with the time of the last check.
- `/add <url>` – add a repository in one line, for example `/add https://github.com/psf/requests`.
- `/export` – export the list of your repositories.

### Main menu (persistent keyboard)

- **📋 My repositories** – shows the list of tracked repositories with pagination.
- **➕ Add repository** – starts the add-repository dialog.
- **⚙️ Settings** – release translation and interface language.

### Managing repositories

**Adding**  
Press "➕ Add repository" and send the full URL of a public GitHub repository, for example:  
`https://github.com/psf/requests`

The bot verifies that the repository exists, records its latest known release and adds it to your list. If `GITHUB_TOKEN` is set, you can also add private repositories the token has access to.

**Viewing**  
Tap a repository name in the list. A detailed view opens with:
- the repository link;
- the last three releases (tag, name, date);
- the date of the last check.

Buttons in the detailed view:
- **✏️ Edit** – change the repository URL (validated again).
- **🗑 Delete** – remove the repository after confirmation.
- **⬅️ Back** – return to the list.

**Manual check of a single repository**  
In the `/check` view, every repository has a 🔄 button — it forces a fresh fetch and updates the release cache.

### Background monitoring

The bot automatically checks all unique repositories once an hour (by default).  
When a new release is found (its ID is greater than the stored one), the subscriber gets a direct message.  
The notification contains the repository name, the tag, a link to the release and the full release notes.

### One-shot run on a schedule

Instead of a bot that runs around the clock, you can run a single check and exit:

```bash
python main.py --once
```

Before the check, the bot applies the commands queued since the previous run
(Telegram keeps them for 24 hours) — for example a `/add https://github.com/psf/requests`
sent at any point in between. The menu and buttons do not work in this mode;
notifications arrive already translated (the user's language, otherwise
`TARGET_LANG`) and without the translate button. On Windows the console can be
hidden by running `pythonw.exe` instead of `python.exe`; the task's working
directory is the project root (where `.env` and `subscriptions.json` live).

## Translations

The interface is gettext-based. English source strings live in the code and are
wrapped in `_()`; translations are catalogs under `locales/<language>/LC_MESSAGES/`.
Each user's language is stored in `subscriptions.json` (`ui_lang`, default `en`).

After changing or adding a string:

```bash
pybabel extract -F babel.cfg -k _ -o locales/messages.pot .
pybabel update -d locales -D messages -i locales/messages.pot --no-fuzzy-matching
pybabel compile -d locales -D messages   # the bot loads only the .mo file
```

To add a language, create its catalog once, translate it and compile:

```bash
pybabel init -d locales -D messages -l <language-code>
# fill in locales/<language-code>/LC_MESSAGES/messages.po
pybabel compile -d locales -D messages
```

The test suite fails if a string in the code has no translation or the compiled
`.mo` is older than the `.po`.

## Logging

Logs are written both to the console and to the file `logs/bot.log`.  
Rotation is configured: at 5 MB a new file is created and the old one is archived (up to 3 files are kept).  
Log level is `INFO`. On errors the full traceback goes to the console and the log.

## Limitations

- **GitHub API limits**  
  - Without a token GitHub allows **60 requests per hour** per IP. With many repositories or frequent manual checks you may hit the limit.  
  - If `GITHUB_TOKEN` is set in `.env`, the limit rises to **5000 requests per hour**.  
  - The token also lets you track the private repositories it has access to. You can get one in [GitHub settings](https://github.com/settings/tokens).

- **Subscription storage** – all data is stored locally in `subscriptions.json`. Back it up when needed.
- **Never run several bot instances** – it leads to duplicated checks and notifications.

## License

The project is distributed under the MIT license (see the `LICENSE` file).
