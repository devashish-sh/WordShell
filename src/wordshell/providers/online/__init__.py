"""Online dictionary and example providers backed by public, documented open APIs."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

from wordshell.config import ONLINE_REQUEST_TIMEOUT_SECONDS, USER_AGENT

JsonFetcher = Callable[[str, float], Any]


class OnlineRequestError(RuntimeError):
    """Raised when an online dictionary API request fails or times out."""


def default_fetch_json(url: str, timeout: float = ONLINE_REQUEST_TIMEOUT_SECONDS) -> Any:
    """Fetch and parse JSON from a public HTTPS endpoint using Python stdlib."""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise OnlineRequestError(f"HTTP {exc.code} from '{url}': {exc.reason}") from exc
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise OnlineRequestError(f"Request failed for '{url}': {exc}") from exc
