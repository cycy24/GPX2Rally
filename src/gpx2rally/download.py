"""HTTP downloads shared by every module: one user agent, one retry loop. Standard library only (diagnostics runs without numpy)."""

import http.client
import time
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from typing import TypeVar

T = TypeVar("T")
AGENT = "gpx2rally/0.3"
# what a bad network or a bad answer raises; URLError, TimeoutError and ConnectionError are all OSError
FAILURES = (OSError, http.client.HTTPException, ValueError, KeyError)


def fetch(
    url: str,
    timeout: float,
    params: dict | None = None,
    form: dict | None = None,
    byte_range: tuple[int, int] | None = None,
    limit: int | None = None,
) -> bytes:
    """Body of one request. `form` makes it a POST; `byte_range` is (first byte, byte after the last)."""
    if params:
        url += urllib.parse.urlencode(params)
    headers = {"User-Agent": AGENT}
    if byte_range:
        headers["Range"] = f"bytes={byte_range[0]}-{byte_range[1] - 1}"
    body = urllib.parse.urlencode(form).encode() if form else None
    with urllib.request.urlopen(urllib.request.Request(url, body, headers), timeout=timeout) as answer:
        if byte_range and answer.status != 206:
            raise ValueError("lecture partielle refusée")
        return answer.read(limit)


def retry(
    request: Callable[[int, float], T], timeouts: Iterable[float], message: str = "{}", first_pause: float = 1
) -> T:
    """Result of request(attempt, timeout), tried once per timeout with growing pauses.

    Raises ConnectionError with `message`, where {} is the last failure."""
    failure = None
    for attempt, timeout in enumerate(timeouts):
        if attempt:
            time.sleep(first_pause + attempt - 1)
        try:
            return request(attempt, timeout)
        except FAILURES as e:
            failure = e
    raise ConnectionError(message.format(failure))
