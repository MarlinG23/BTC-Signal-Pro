"""In-memory login throttle. The backend runs as a single process."""

import time
from collections import deque

WINDOW_S = 15 * 60
MAX_PER_CLIENT = 5
# The client address comes from a proxy header that callers can forge, so a
# second limit applies per username whatever the address. It is much higher so
# that an outsider cannot trivially lock a known user out.
MAX_PER_USERNAME = 50
MAX_TRACKED_KEYS = 10_000


class LoginThrottle:
    def __init__(self) -> None:
        self._attempts: dict[tuple[str, str], deque[float]] = {}

    def _recent(self, key: tuple[str, str], now: float) -> deque[float]:
        attempts = self._attempts.setdefault(key, deque())
        while attempts and attempts[0] <= now - WINDOW_S:
            attempts.popleft()
        return attempts

    def _prune(self, now: float) -> None:
        for key in list(self._attempts):
            if not self._recent(key, now):
                del self._attempts[key]
        while len(self._attempts) > MAX_TRACKED_KEYS:
            del self._attempts[next(iter(self._attempts))]

    def start_attempt(self, username: str, client: str) -> int:
        """Count an attempt. Returns 0 if allowed, else seconds to wait.

        Attempts are counted before the password is checked, so a burst of
        parallel requests cannot slip through together.
        """
        now = time.monotonic()
        if len(self._attempts) > MAX_TRACKED_KEYS:
            self._prune(now)
        limits = (((username, client), MAX_PER_CLIENT), ((username, ""), MAX_PER_USERNAME))
        for key, limit in limits:
            attempts = self._recent(key, now)
            if len(attempts) >= limit:
                return int(attempts[0] + WINDOW_S - now) + 1
        for key, _ in limits:
            self._attempts[key].append(now)
        return 0

    def undo_attempt(self, username: str, client: str) -> None:
        """Forget the latest attempt, for logins that failed on our side."""
        for key in ((username, client), (username, "")):
            attempts = self._attempts.get(key)
            if attempts:
                attempts.pop()

    def succeeded(self, username: str, client: str) -> None:
        self.undo_attempt(username, client)
        self._attempts.pop((username, client), None)

    def reset(self) -> None:
        self._attempts.clear()
