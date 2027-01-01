"""Backup API keys: switch to the next one when a key stops working."""

import os

# Invalid or expired key, no credit left, access blocked, rate or quota limit.
KEY_ERROR_STATUSES = {401, 402, 403, 429}


def load_keys(name: str) -> list[str]:
    """Read one key, or several separated by commas, from an environment variable."""
    keys = [key.strip() for key in os.environ.get(name, "").split(",") if key.strip()]
    if not keys:
        raise KeyError(name)
    return list(dict.fromkeys(keys))


class KeyRing:
    """Keeps using the last key that worked."""

    def __init__(self, items: list):
        self._items = items
        self._current = 0

    def candidates(self):
        """Yield (index, item, is_last), trying each item once."""
        start = self._current
        count = len(self._items)
        for attempt in range(count):
            index = (start + attempt) % count
            yield index, self._items[index], attempt == count - 1

    def keep(self, index: int):
        self._current = index
