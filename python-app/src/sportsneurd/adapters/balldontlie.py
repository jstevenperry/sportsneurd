"""HTTP client for the balldontlie API with process-wide request throttling."""

import logging
import threading
import time
from collections.abc import Callable

import httpx

logger = logging.getLogger(__name__)

BALLDONTLIE_BASE_URL = "https://api.balldontlie.io"
REQUEST_TIMEOUT_SECONDS = 30.0


class RequestThrottle:
    """Ensures at least ``interval_seconds`` elapse between outbound requests."""

    def __init__(
        self,
        interval_seconds: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._interval = interval_seconds
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._last_request: float | None = None

    def wait(self, interval_seconds: float | None = None) -> None:
        interval = self._interval if interval_seconds is None else interval_seconds
        with self._lock:
            if self._last_request is not None:
                remaining = self._last_request + interval - self._clock()
                if remaining > 0:
                    logger.info("Waiting for next request slot seconds=%.1f", remaining)
                    self._sleep(remaining)
            self._last_request = self._clock()


class BalldontlieClient:
    """Sends authenticated GET requests, waiting on the shared throttle first."""

    def __init__(
        self,
        *,
        api_token: str,
        throttle: RequestThrottle,
        base_url: str = BALLDONTLIE_BASE_URL,
        transport: httpx.BaseTransport | None = None,
        interval_seconds: float | None = None,
    ) -> None:
        self._throttle = throttle
        self._interval_seconds = interval_seconds
        self._http = httpx.Client(
            base_url=base_url,
            headers={"Authorization": api_token, "Accept": "application/json"},
            timeout=REQUEST_TIMEOUT_SECONDS,
            transport=transport,
        )

    def get(
        self, path: str, params: tuple[tuple[str, str], ...] = ()
    ) -> httpx.Response:
        self._throttle.wait(self._interval_seconds)
        return self._http.get(path, params=params)

    def close(self) -> None:
        self._http.close()

    def slow_down(self, interval_seconds: float) -> None:
        """Raise the request interval to at least ``interval_seconds``."""
        if self._interval_seconds is None:
            self._interval_seconds = interval_seconds
        else:
            self._interval_seconds = max(self._interval_seconds, interval_seconds)
