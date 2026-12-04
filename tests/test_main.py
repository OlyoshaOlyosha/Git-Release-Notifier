"""Tests for main: draining Telegram updates queued while the bot was offline."""

from types import SimpleNamespace

import main
from main import drain_updates


def _u(update_id):
    return SimpleNamespace(update_id=update_id)


class _Bot:
    def __init__(self, batches):
        self._batches = list(batches)
        self.offsets = []

    async def get_updates(self, offset=None, timeout=0):
        self.offsets.append(offset)
        return self._batches.pop(0) if self._batches else []


class _DP:
    def __init__(self):
        self.fed = []

    async def feed_update(self, bot, update):
        self.fed.append(update.update_id)


async def test_drain_processes_all_queued_batches_then_stops():
    bot = _Bot([[_u(1), _u(2)], [_u(3)]])
    dp = _DP()
    assert await drain_updates(bot, dp) == 3
    assert dp.fed == [1, 2, 3]
    # Confirms only what was delivered: offset = last update id + 1, empty poll ends the drain.
    assert bot.offsets == [None, 3, 4]


async def test_drain_without_pending_updates_feeds_nothing():
    bot = _Bot([])
    dp = _DP()
    assert await drain_updates(bot, dp) == 0
    assert dp.fed == []


async def test_drain_keeps_going_when_one_update_handler_fails():
    """A failing handler must not drop the updates queued behind it."""

    class _FailingDP(_DP):
        async def feed_update(self, bot, update):
            if update.update_id == 2:
                raise RuntimeError("boom")
            await super().feed_update(bot, update)

    bot = _Bot([[_u(1), _u(2), _u(3)]])
    dp = _FailingDP()
    assert await drain_updates(bot, dp) == 2
    assert dp.fed == [1, 3]
    assert bot.offsets[-1] == 4


def test_main_imports_without_starting_the_bot():
    """Importing main must have no side effects; the bot starts only under __main__."""
    assert callable(main.main)
