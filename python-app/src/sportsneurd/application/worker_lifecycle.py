"""Worker reservations, activity tracking, and incremental log reading."""

import codecs
import os
import secrets
import threading
import time
import uuid
from collections.abc import Callable

from sportsneurd.status import StatusService


class InvalidWorkerLease(Exception):
    """The request does not hold the current worker reservation."""


class WorkerLifecycle:
    def __init__(
        self,
        status: StatusService,
        idle_seconds: float,
        *,
        startup: bool = False,
        lease_seconds: float = 900,
        extra_activity: Callable[[], tuple[bool, float]] | None = None,
    ) -> None:
        self._status = status
        self._idle_seconds = idle_seconds
        self._lease_seconds = lease_seconds
        self._extra_activity = extra_activity
        self._lock = threading.Lock()
        self._lease: str | None = "startup" if startup else None
        self._startup = startup
        self._requests = 0
        self._stopping = False
        self._draining = False
        self.last_activity = time.monotonic()
        self._lease_deadline = self.last_activity + (
            max(lease_seconds, 120) if startup else lease_seconds
        )

    def _activity(self) -> tuple[bool, float]:
        active, ended = self._status.activity()
        if self._extra_activity is not None:
            extra_active, extra_ended = self._extra_activity()
            return active or extra_active, max(ended, extra_ended)
        return active, ended

    def _expire_lease(self, active: bool, last_end: float) -> None:
        if (
            self._lease is not None
            and not self._requests
            and not active
            and time.monotonic() >= max(
                self._lease_deadline, last_end + self._lease_seconds
            )
        ):
            self._lease = None
            self._startup = False
            self.last_activity = max(
                self._lease_deadline, last_end + self._lease_seconds
            )

    def finish_startup(self) -> str:
        with self._lock:
            active, last_end = self._activity()
            self._expire_lease(active, last_end)
            if self._startup:
                self._lease = uuid.uuid4().hex
                self._startup = False
                self._lease_deadline = time.monotonic() + self._lease_seconds
            if self._lease is None:
                raise ValueError("startup reservation is no longer available")
            return self._lease

    def acquire(self) -> str | None:
        with self._lock:
            active, last_end = self._activity()
            self._expire_lease(active, last_end)
            if (
                self._stopping
                or self._draining
                or self._lease is not None
                or self._requests
                or active
            ):
                return None
            self._lease = uuid.uuid4().hex
            self._lease_deadline = time.monotonic() + self._lease_seconds
            return self._lease

    def release(self, lease: str | None) -> bool:
        with self._lock:
            active, last_end = self._activity()
            self._expire_lease(active, last_end)
            if self._lease is None or self._lease != lease:
                return False
            self._lease = None
            self.last_activity = time.monotonic()
            return True

    def renew(self, lease: str | None) -> bool:
        with self._lock:
            active, last_end = self._activity()
            self._expire_lease(active, last_end)
            if self._lease is None or self._lease != lease or self._draining:
                return False
            self._lease_deadline = time.monotonic() + self._lease_seconds
            return True

    def begin_request(
        self, *, require_lease: bool = False, lease: str | None = None
    ) -> bool:
        with self._lock:
            active, last_end = self._activity()
            self._expire_lease(active, last_end)
            if require_lease:
                if (
                    lease is None
                    or self._lease is None
                    or self._startup
                    or not secrets.compare_digest(
                        lease.encode(), self._lease.encode()
                    )
                ):
                    raise InvalidWorkerLease
            if self._stopping or self._draining:
                return False
            self._requests += 1
            return True

    def end_request(self) -> None:
        with self._lock:
            self._requests -= 1
            self.last_activity = time.monotonic()
            if self._lease is not None:
                self._lease_deadline = self.last_activity + self._lease_seconds

    def request_shutdown(self) -> bool:
        with self._lock:
            active, last_end = self._activity()
            self._expire_lease(active, last_end)
            if self._stopping or self._lease is not None or self._requests or active:
                return False
            self._stopping = True
            return True

    def should_stop(self, now: float | None = None) -> bool:
        with self._lock:
            active, last_end = self._activity()
            self._expire_lease(active, last_end)
            if (
                self._stopping
                or (self._lease is not None and not self._draining)
                or self._requests
                or active
                or (
                    not self._draining
                    and (now if now is not None else time.monotonic())
                    - max(self.last_activity, last_end)
                    < self._idle_seconds
                )
            ):
                return False
            self._stopping = True
            return True

    def drain(self) -> None:
        with self._lock:
            self._draining = True


def read_log(fd: int, offset: int) -> tuple[str, int]:
    size = os.fstat(fd).st_size
    if offset < 0 or offset > size:
        raise ValueError("offset is outside the log")
    if offset < size and os.pread(fd, 1, offset)[0] & 0xC0 == 0x80:
        raise ValueError("offset is not a UTF-8 character boundary")
    data = os.pread(fd, min(size - offset, 1_048_576), offset)
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    text = decoder.decode(data, final=False)
    pending, _ = decoder.getstate()
    return text, offset + len(data) - len(pending)
