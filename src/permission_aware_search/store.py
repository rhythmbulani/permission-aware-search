"""A small client for Upstash Redis, which every copy of the app shares."""

import json
import urllib.request
from threading import Lock


class StoreUnavailable(Exception):
    """The shared store could not be reached or sent something unusable."""


class Store:
    def __init__(self, url: str, token: str, timeout: float = 3):
        self._url = url.rstrip("/") + "/multi-exec"
        self._token = token
        self._timeout = timeout
        self._commands = 0
        self._lock = Lock()

    def run(self, *commands: list[str]) -> list:
        """Run the commands as one step and return their results."""
        with self._lock:
            self._commands += len(commands)
        request = urllib.request.Request(
            self._url,
            data=json.dumps(commands).encode(),
            headers={"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                results = [reply["result"] for reply in json.load(response)]
            if len(results) != len(commands):
                raise ValueError
        except (OSError, ValueError, KeyError, TypeError) as error:
            # Only the kind of error, so an address or token can't end up in a log.
            raise StoreUnavailable(f"Shared store failed: {type(error).__name__}") from None
        return results

    def take_command_count(self) -> int:
        """How many commands were sent since this was last asked."""
        with self._lock:
            count, self._commands = self._commands, 0
            return count
