"""A small in-memory rate limiter.

Counts are kept per gateway process, so run one gateway or move the counts to
a shared store before adding more.
"""

import time


class RateLimiter:
    """Allow each client a number of requests inside a time window."""

    def __init__(self, max_requests: int, window_seconds: int):
        """Create the limiter.

        Args:
            max_requests: Requests allowed in one window.
            window_seconds: Length of the window.
        """
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.request_times: dict[str, list[float]] = {}

    def allow(self, client_id: str) -> bool:
        """Record a request and say whether it is within the limit.

        Args:
            client_id: Who is calling, for example an IP address.

        Returns:
            bool: False when the client has used up the window.
        """
        now = time.monotonic()
        recent_times = []
        for request_time in self.request_times.get(client_id, []):
            if now - request_time < self.window_seconds:
                recent_times.append(request_time)

        allowed = len(recent_times) < self.max_requests
        if allowed:
            recent_times.append(now)
        self.request_times[client_id] = recent_times
        return allowed
