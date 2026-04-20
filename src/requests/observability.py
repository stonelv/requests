"""
requests.observability
~~~~~~~~~~~~~~~~~~~~~~

This module provides observability features for Requests, including:
- Request ID generation and tracking
- Metrics collection (redirect count, retry exhausted count, elapsed time, etc.)
- Event hooks for monitoring integration
"""

import time
import uuid
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Dict, Optional


def generate_request_id() -> str:
    """Generate a unique request ID using UUID4.
    
    :return: A string representation of a UUID4.
    """
    return str(uuid.uuid4())


@dataclass
class RequestMetrics:
    """Metrics collected for a single request lifecycle.
    
    This class tracks various metrics throughout the request lifecycle,
    including timing information, redirect counts, retry exhausted counts,
    and the final status of the request.
    
    Attributes:
        request_id: Unique identifier for the request.
        method: HTTP method used (GET, POST, etc.).
        url: Original URL requested.
        final_url: Final URL after all redirects.
        start_time: Timestamp when the request started (seconds since epoch).
        end_time: Timestamp when the request completed (seconds since epoch).
        redirect_count: Number of redirects followed.
        retry_exhausted_count: Number of exhausted retries.
            Important: This is only populated when retries are exhausted
            (i.e., when the request fails with RetryError/ConnectionError).
            Due to urllib3's internal design, successful retries are not tracked.
            If retries succeed, this will be 0.
            The count comes directly from MaxRetryError.history,
            which contains the actual retry attempts.
        final_status: Final HTTP status code (or None if request failed).
        exception: Exception if the request failed, None otherwise.
        extra: Additional user-defined metrics.
    """
    
    request_id: str = field(default_factory=generate_request_id)
    method: Optional[str] = None
    url: Optional[str] = None
    final_url: Optional[str] = None
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    redirect_count: int = 0
    retry_exhausted_count: int = 0
    final_status: Optional[int] = None
    exception: Optional[Exception] = None
    extra: Dict[str, Any] = field(default_factory=dict)
    
    @property
    def elapsed(self) -> timedelta:
        """Total elapsed time for the request.
        
        :return: A timedelta representing the elapsed time, or zero
                 if the request hasn't completed.
        """
        if self.start_time is None:
            return timedelta(0)
        end = self.end_time if self.end_time is not None else time.time()
        return timedelta(seconds=end - self.start_time)
    
    @property
    def is_success(self) -> bool:
        """Check if the request was successful.
        
        A request is considered successful if:
        - It completed without exception
        - The final status code is a 2xx or 3xx (non-error) status
        
        :return: True if the request was successful, False otherwise.
        """
        if self.exception is not None:
            return False
        if self.final_status is None:
            return False
        return 200 <= self.final_status < 400
    
    def start(self) -> None:
        """Mark the start time of the request."""
        self.start_time = time.time()
    
    def end(self, status: Optional[int] = None, exception: Optional[Exception] = None) -> None:
        """Mark the end time of the request and record final status.
        
        :param status: The final HTTP status code.
        :param exception: The exception if the request failed.
        """
        self.end_time = time.time()
        if status is not None:
            self.final_status = status
        if exception is not None:
            self.exception = exception
    
    def increment_redirect(self) -> None:
        """Increment the redirect count by 1."""
        self.redirect_count += 1
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert metrics to a dictionary for logging/serialization.
        
        Note: This dictionary includes both `retry_exhausted_count` and
        the legacy `retry_count` key (for backward compatibility). Both
        keys have the same value.
        
        :return: A dictionary representation of the metrics.
        """
        return {
            "request_id": self.request_id,
            "method": self.method,
            "url": self.url,
            "final_url": self.final_url,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "elapsed_seconds": self.elapsed.total_seconds(),
            "redirect_count": self.redirect_count,
            "retry_exhausted_count": self.retry_exhausted_count,
            "retry_count": self.retry_exhausted_count,  # Legacy key for backward compatibility
            "final_status": self.final_status,
            "is_success": self.is_success,
            "exception_type": type(self.exception).__name__ if self.exception else None,
            "exception_message": str(self.exception) if self.exception else None,
            "extra": self.extra,
        }
    
    def __repr__(self) -> str:
        status = self.final_status if self.final_status is not None else "N/A"
        elapsed = f"{self.elapsed.total_seconds():.3f}s"
        return (
            f"<RequestMetrics id={self.request_id[:8]}... "
            f"status={status} elapsed={elapsed} "
            f"redirects={self.redirect_count} "
            f"retries_exhausted={self.retry_exhausted_count}>"
        )


class RequestContext:
    """Context manager for tracking request metrics.
    
    This context manager simplifies tracking request metrics by
    automatically starting and ending the timing, and providing
    easy access to increment counters.
    
    Usage::
        with RequestContext(method="GET", url="https://example.com") as ctx:
            # Make request...
            ctx.metrics.increment_redirect()  # if redirect occurs
            response = make_request()
            ctx.metrics.final_status = response.status_code
        
        print(ctx.metrics.elapsed)
    """
    
    def __init__(self, method: Optional[str] = None, url: Optional[str] = None,
                 request_id: Optional[str] = None):
        """Initialize the request context.
        
        :param method: HTTP method.
        :param url: Request URL.
        :param request_id: Optional request ID (auto-generated if not provided).
        """
        self.metrics = RequestMetrics(
            method=method,
            url=url,
            request_id=request_id if request_id else generate_request_id(),
        )
    
    def __enter__(self) -> "RequestContext":
        self.metrics.start()
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb) -> bool:
        self.metrics.end(exception=exc_val)
        return False
