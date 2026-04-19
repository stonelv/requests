"""
Tests for retry functionality in requests.adapters.

Test Coverage Matrix:
┌─────────────────────────────────────────────────────────────────────────┐
│ 1. Configuration Tests                                                   │
│    - RetryConfig default/ custom initialization                          │
│    - HTTPAdapter configuration (all parameter combinations)            │
│    - Backwards compatibility with old max_retries usage                 │
├─────────────────────────────────────────────────────────────────────────┤
│ 2. Retry Behavior Tests (using urllib3 Retry.is_retry/increment)      │
│    - 5xx status codes (500, 502, 503, 504): SHOULD retry             │
│    - 429/408 status codes: SHOULD retry (in default forcelist)         │
│    - 4xx status codes (400, 401, 403, 404): SHOULD NOT retry         │
│    - ConnectTimeoutError: retry_on_connect controls                      │
│    - NewConnectionError: retry_on_connect controls                      │
│    - ReadTimeoutError: retry_on_read controls                           │
│    - Retry count tracking via increment() + history                     │
│    - Backoff calculation verification                                    │
├─────────────────────────────────────────────────────────────────────────┤
│ 3. HTTPAdapter Exception Mapping Tests                                   │
│    - MaxRetryError(ResponseError) → RetryError                         │
│    - MaxRetryError(ConnectTimeoutError) → ConnectTimeout               │
│    - MaxRetryError(NewConnectionError) → ConnectionError               │
│    - ReadTimeoutError → ReadTimeout                                     │
│    - ProtocolError → ConnectionError                                    │
├─────────────────────────────────────────────────────────────────────────┤
│ 4. Integration Tests                                                     │
│    - Session + RetryConfig integration                                   │
│    - Session + keyword arguments integration                             │
│    - Default values verification                                         │
└─────────────────────────────────────────────────────────────────────────┘
"""

import pytest
from unittest import mock

import requests
from requests.adapters import (
    DEFAULT_RETRY_STATUS_CODES,
    DEFAULT_RETRY_METHODS,
    RetryConfig,
    HTTPAdapter,
)
from requests.exceptions import (
    ConnectionError,
    ConnectTimeout,
    ReadTimeout,
    RetryError,
)
from urllib3.exceptions import (
    ConnectTimeoutError,
    MaxRetryError,
    NewConnectionError,
    ProtocolError,
    ReadTimeoutError,
    ResponseError,
)
from urllib3.util.retry import Retry


def test_request_url_trims_leading_path_separators():
    """See also https://github.com/psf/requests/issues/6643."""
    a = HTTPAdapter()
    p = requests.Request(method="GET", url="http://127.0.0.1:10000//v:h").prepare()
    assert "/v:h" == a.request_url(p, {})


class MockResponse:
    """Mock HTTP response for testing Retry behavior."""

    def __init__(self, status, headers=None):
        self.status = status
        self.headers = headers or {}


class TestRetryConfigUnit:
    """
    Unit tests for RetryConfig configuration.

    Tests:
    - Default initialization values
    - Custom initialization values
    - Conversion to urllib3 Retry object
    """

    def test_default_initialization(self):
        config = RetryConfig()
        assert config.max_retries == 0
        assert config.retry_on_connect is True
        assert config.retry_on_read is False
        assert config.retry_on_status is True
        assert config.status_forcelist == DEFAULT_RETRY_STATUS_CODES
        assert config.allowed_methods == DEFAULT_RETRY_METHODS
        assert config.backoff_factor == 0.0
        assert config.backoff_max == 120.0
        assert config.backoff_jitter == 0.0
        assert config.respect_retry_after_header is True

    def test_custom_initialization(self):
        config = RetryConfig(
            max_retries=5,
            retry_on_connect=False,
            retry_on_read=True,
            retry_on_status=False,
            status_forcelist={500, 502, 503},
            allowed_methods={"GET", "POST"},
            backoff_factor=0.5,
            backoff_max=60.0,
            backoff_jitter=0.2,
            respect_retry_after_header=False,
        )
        assert config.max_retries == 5
        assert config.retry_on_connect is False
        assert config.retry_on_read is True
        assert config.retry_on_status is False
        assert config.status_forcelist == {500, 502, 503}
        assert config.allowed_methods == {"GET", "POST"}
        assert config.backoff_factor == 0.5
        assert config.backoff_max == 60.0
        assert config.backoff_jitter == 0.2
        assert config.respect_retry_after_header is False

    def test_to_urllib3_retry_zero_retries(self):
        config = RetryConfig(max_retries=0)
        retry = config.to_urllib3_retry()
        assert isinstance(retry, Retry)
        assert retry.total == 0
        assert retry.read is False

    def test_to_urllib3_retry_with_retries(self):
        config = RetryConfig(
            max_retries=3,
            retry_on_connect=True,
            retry_on_read=True,
            retry_on_status=True,
            status_forcelist={500, 502},
            allowed_methods={"GET"},
            backoff_factor=0.5,
            backoff_max=30.0,
            backoff_jitter=0.1,
        )
        retry = config.to_urllib3_retry()
        assert isinstance(retry, Retry)
        assert retry.total == 3
        assert retry.connect == 3
        assert retry.read == 3
        assert retry.status == 3
        assert retry.redirect == 0
        assert retry.status_forcelist == {500, 502}
        assert retry.allowed_methods == {"GET"}
        assert retry.backoff_factor == 0.5
        assert retry.backoff_max == 30.0
        assert retry.backoff_jitter == 0.1

    def test_to_urllib3_retry_disabled_types(self):
        config = RetryConfig(
            max_retries=3,
            retry_on_connect=False,
            retry_on_read=False,
            retry_on_status=False,
        )
        retry = config.to_urllib3_retry()
        assert retry.total == 3
        assert retry.connect == 0
        assert retry.read == 0
        assert retry.status == 0


class TestHTTPAdapterConfiguration:
    """
    Tests for HTTPAdapter retry configuration.

    Tests:
    - Default configuration (no retries)
    - max_retries as integer
    - max_retries as urllib3 Retry object
    - retry_config as RetryConfig object
    - retry_config takes precedence over max_retries
    - Keyword arguments for retry configuration
    - Backwards compatibility
    """

    def test_default_no_retry(self):
        adapter = HTTPAdapter()
        assert adapter.max_retries.total == 0

    def test_with_max_retries_int(self):
        adapter = HTTPAdapter(max_retries=3)
        assert adapter.max_retries.total == 3

    def test_with_max_retries_urllib3_retry(self):
        urllib3_retry = Retry(total=5, status_forcelist=[500])
        adapter = HTTPAdapter(max_retries=urllib3_retry)
        assert adapter.max_retries is urllib3_retry

    def test_with_retry_config(self):
        config = RetryConfig(max_retries=3, backoff_factor=0.5)
        adapter = HTTPAdapter(retry_config=config)
        assert adapter.max_retries.total == 3
        assert adapter.max_retries.backoff_factor == 0.5

    def test_retry_config_takes_precedence(self):
        config = RetryConfig(max_retries=5)
        adapter = HTTPAdapter(max_retries=2, retry_config=config)
        assert adapter.max_retries.total == 5

    def test_with_backoff_parameters(self):
        adapter = HTTPAdapter(
            max_retries=3,
            backoff_factor=0.5,
            backoff_max=60.0,
            backoff_jitter=0.1,
        )
        assert adapter.max_retries.backoff_factor == 0.5
        assert adapter.max_retries.backoff_max == 60.0
        assert adapter.max_retries.backoff_jitter == 0.1

    def test_with_status_forcelist(self):
        adapter = HTTPAdapter(
            max_retries=3,
            status_forcelist={500, 502, 503, 504},
        )
        assert adapter.max_retries.status_forcelist == {500, 502, 503, 504}

    def test_with_retry_on_read_enabled(self):
        adapter = HTTPAdapter(max_retries=3, retry_on_read=True)
        assert adapter.max_retries.read == 3

    def test_with_retry_on_connect_disabled(self):
        adapter = HTTPAdapter(max_retries=3, retry_on_connect=False)
        assert adapter.max_retries.connect == 0

    def test_zero_max_retries_disables_retries(self):
        adapter = HTTPAdapter(max_retries=0)
        assert adapter.max_retries.total == 0
        assert adapter.max_retries.read is False

    def test_negative_max_retries_disables_retries(self):
        adapter = HTTPAdapter(max_retries=-1)
        assert adapter.max_retries.total == 0

    def test_backwards_compatibility(self):
        adapter1 = HTTPAdapter()
        assert adapter1.max_retries.total == 0

        adapter2 = HTTPAdapter(max_retries=3)
        assert adapter2.max_retries.total == 3

        urllib3_retry = Retry(total=5)
        adapter3 = HTTPAdapter(max_retries=urllib3_retry)
        assert adapter3.max_retries is urllib3_retry


class TestRetryBehavior:
    """
    BEHAVIORAL tests for retry logic using urllib3 Retry class.

    These tests verify the actual retry behavior by:
    1. Using Retry.is_retry() to check if an error should trigger a retry
    2. Using Retry.increment() with error parameter to track retry count
    3. Verifying history length to confirm actual retry attempts

    Test Pairs:
    - retry_on_connect: ON vs OFF (ConnectTimeoutError, NewConnectionError)
    - retry_on_read: ON vs OFF (ReadTimeoutError)
    - Status codes: 5xx (retry) vs 4xx (no retry)
    """

    @pytest.fixture
    def retry_with_connect_enabled(self):
        """Retry with connect retries enabled, read disabled."""
        return Retry(total=2, connect=2, read=0, status=2, status_forcelist=[500, 502, 503])

    @pytest.fixture
    def retry_with_connect_disabled(self):
        """Retry with connect retries disabled."""
        return Retry(total=2, connect=0, read=0, status=2, status_forcelist=[500, 502, 503])

    @pytest.fixture
    def retry_with_read_enabled(self):
        """Retry with read retries enabled."""
        return Retry(total=2, connect=2, read=2, status=2, status_forcelist=[500, 502, 503])

    @pytest.fixture
    def retry_with_read_disabled(self):
        """Retry with read retries disabled (default)."""
        return Retry(total=2, connect=2, read=0, status=2, status_forcelist=[500, 502, 503])

    @pytest.fixture
    def retry_with_default_config(self):
        """Retry with default config from RetryConfig."""
        config = RetryConfig(max_retries=2)
        return config.to_urllib3_retry()

    # ============================================================
    # Status Code Retry Tests
    # ============================================================

    def test_500_should_retry(self, retry_with_default_config):
        """500 Internal Server Error SHOULD trigger retry."""
        result = retry_with_default_config.is_retry(method="GET", status_code=500)
        assert result is True

    def test_502_should_retry(self, retry_with_default_config):
        """502 Bad Gateway SHOULD trigger retry."""
        result = retry_with_default_config.is_retry(method="GET", status_code=502)
        assert result is True

    def test_503_should_retry(self, retry_with_default_config):
        """503 Service Unavailable SHOULD trigger retry."""
        result = retry_with_default_config.is_retry(method="GET", status_code=503)
        assert result is True

    def test_504_should_retry(self, retry_with_default_config):
        """504 Gateway Timeout SHOULD trigger retry."""
        result = retry_with_default_config.is_retry(method="GET", status_code=504)
        assert result is True

    def test_429_should_retry(self, retry_with_default_config):
        """429 Too Many Requests SHOULD trigger retry (in default forcelist)."""
        result = retry_with_default_config.is_retry(method="GET", status_code=429)
        assert result is True

    def test_408_should_retry(self, retry_with_default_config):
        """408 Request Timeout SHOULD trigger retry (in default forcelist)."""
        result = retry_with_default_config.is_retry(method="GET", status_code=408)
        assert result is True

    def test_404_should_not_retry(self, retry_with_default_config):
        """404 Not Found SHOULD NOT trigger retry (not in default forcelist)."""
        result = retry_with_default_config.is_retry(method="GET", status_code=404)
        assert result is False

    def test_400_should_not_retry(self, retry_with_default_config):
        """400 Bad Request SHOULD NOT trigger retry."""
        result = retry_with_default_config.is_retry(method="GET", status_code=400)
        assert result is False

    def test_401_should_not_retry(self, retry_with_default_config):
        """401 Unauthorized SHOULD NOT trigger retry."""
        result = retry_with_default_config.is_retry(method="GET", status_code=401)
        assert result is False

    def test_403_should_not_retry(self, retry_with_default_config):
        """403 Forbidden SHOULD NOT trigger retry."""
        result = retry_with_default_config.is_retry(method="GET", status_code=403)
        assert result is False

    # ============================================================
    # Retry Count Tracking (increment + history)
    # ============================================================

    def test_5xx_retry_count_tracking(self):
        """
        Test that 5xx errors correctly track retry count via increment().

        Scenario:
        - Request 1: 500 (retry allowed) → history length = 1
        - Request 2: 500 (retry allowed) → history length = 2
        - Request 3: 500 (retry exhausted) → MaxRetryError

        Expected: 2 retries allowed, total 3 requests
        """
        retry = Retry(total=2, status_forcelist=[500])
        error = ResponseError("500 Internal Server Error")

        assert len(retry.history) == 0

        r1 = retry.increment(method="GET", error=error)
        assert len(r1.history) == 1

        r2 = r1.increment(method="GET", error=error)
        assert len(r2.history) == 2

        with pytest.raises(MaxRetryError):
            r2.increment(method="GET", error=error)

    def test_5xx_fail_then_success_scenario(self):
        """
        Test 5xx failure followed by success scenario.

        This simulates:
        - Request 1: 500 (retry count = 1)
        - Request 2: 502 (retry count = 2)
        - Request 3: 200 (success, no further retry)

        Expected: history length reflects actual retries made
        """
        retry = Retry(total=2, status_forcelist=[500, 502, 503])

        r1 = retry.increment(method="GET", error=ResponseError("500 Internal Server Error"))
        assert len(r1.history) == 1

        r2 = r1.increment(method="GET", error=ResponseError("502 Bad Gateway"))
        assert len(r2.history) == 2

        assert not r2.is_exhausted()

    # ============================================================
    # Connect Timeout Retry Tests (retry_on_connect ON/OFF)
    # ============================================================

    def test_connect_timeout_retry_enabled(self, retry_with_connect_enabled):
        """
        ConnectTimeoutError SHOULD retry when retry_on_connect=True.

        Pair: retry_on_connect enabled vs disabled
        """
        error = ConnectTimeoutError("Connection timed out")
        r1 = retry_with_connect_enabled.increment(method="GET", error=error)
        assert len(r1.history) == 1

    def test_connect_timeout_retry_disabled(self, retry_with_connect_disabled):
        """
        ConnectTimeoutError SHOULD NOT retry when retry_on_connect=False.

        Pair: retry_on_connect enabled vs disabled
        """
        error = ConnectTimeoutError("Connection timed out")
        with pytest.raises(MaxRetryError):
            retry_with_connect_disabled.increment(method="GET", error=error)

    def test_new_connection_error_retry_enabled(self, retry_with_connect_enabled):
        """
        NewConnectionError (network interruption) SHOULD retry when retry_on_connect=True.

        Pair: retry_on_connect enabled vs disabled
        """
        error = NewConnectionError("pool", "Connection refused")
        r1 = retry_with_connect_enabled.increment(method="GET", error=error)
        assert len(r1.history) == 1

    def test_new_connection_error_retry_disabled(self, retry_with_connect_disabled):
        """
        NewConnectionError SHOULD NOT retry when retry_on_connect=False.

        Pair: retry_on_connect enabled vs disabled
        """
        error = NewConnectionError("pool", "Connection refused")
        with pytest.raises(MaxRetryError):
            retry_with_connect_disabled.increment(method="GET", error=error)

    def test_connect_retry_count_tracking(self):
        """
        Test connect error retry count tracking.

        Scenario:
        - Request 1: ConnectTimeoutError (retry count = 1)
        - Request 2: ConnectTimeoutError (retry count = 2)
        - Request 3: ConnectTimeoutError (exhausted)

        Expected: 2 retries when retry_on_connect=True
        """
        retry = Retry(total=2, connect=2, read=0, status=2)
        error = ConnectTimeoutError("Connection timed out")

        assert len(retry.history) == 0

        r1 = retry.increment(method="GET", error=error)
        assert len(r1.history) == 1

        r2 = r1.increment(method="GET", error=error)
        assert len(r2.history) == 2

        with pytest.raises(MaxRetryError):
            r2.increment(method="GET", error=error)

    # ============================================================
    # Read Timeout Retry Tests (retry_on_read ON/OFF)
    # ============================================================

    def test_read_timeout_retry_enabled(self, retry_with_read_enabled):
        """
        ReadTimeoutError SHOULD retry when retry_on_read=True.

        Pair: retry_on_read enabled vs disabled
        """
        error = ReadTimeoutError("pool", "url", "Read timed out")
        r1 = retry_with_read_enabled.increment(method="GET", error=error)
        assert len(r1.history) == 1

    def test_read_timeout_retry_disabled(self, retry_with_read_disabled):
        """
        ReadTimeoutError SHOULD NOT retry when retry_on_read=False (default).

        Pair: retry_on_read enabled vs disabled

        Note: This is the safer default because read timeouts may indicate
        the server is already processing the request, and retrying could
        cause duplicate operations.
        """
        error = ReadTimeoutError("pool", "url", "Read timed out")
        with pytest.raises(MaxRetryError):
            retry_with_read_disabled.increment(method="GET", error=error)

    def test_read_retry_count_tracking(self):
        """
        Test read error retry count tracking when retry_on_read=True.

        Scenario:
        - Request 1: ReadTimeoutError (retry count = 1)
        - Request 2: ReadTimeoutError (retry count = 2)
        - Request 3: ReadTimeoutError (exhausted)

        Expected: 2 retries when retry_on_read=True
        """
        retry = Retry(total=2, connect=2, read=2, status=2)
        error = ReadTimeoutError("pool", "url", "Read timed out")

        assert len(retry.history) == 0

        r1 = retry.increment(method="GET", error=error)
        assert len(r1.history) == 1

        r2 = r1.increment(method="GET", error=error)
        assert len(r2.history) == 2

        with pytest.raises(MaxRetryError):
            r2.increment(method="GET", error=error)

    # ============================================================
    # Backoff Calculation Tests
    # ============================================================

    def test_backoff_calculation_logic(self):
        """
        Test backoff calculation logic.

        urllib3 backoff formula: backoff = backoff_factor * (2 ** (history_length - 1))
        - history_length = 0 or 1: backoff = 0
        - history_length = 2: backoff = backoff_factor * 2^1
        - history_length = 3: backoff = backoff_factor * 2^2
        """
        retry = Retry(
            total=3,
            backoff_factor=0.5,
            backoff_max=10.0,
            backoff_jitter=0.0,
        )

        assert retry.backoff_factor == 0.5
        assert retry.backoff_max == 10.0
        assert retry.backoff_jitter == 0.0

        assert retry.get_backoff_time() == 0.0

        r1 = retry.increment(method="GET", error=ResponseError("500"))
        assert len(r1.history) == 1
        assert r1.get_backoff_time() == 0.0

        r2 = r1.increment(method="GET", error=ResponseError("500"))
        assert len(r2.history) == 2
        assert r2.get_backoff_time() == 1.0

        r3 = r2.increment(method="GET", error=ResponseError("500"))
        assert len(r3.history) == 3
        assert r3.get_backoff_time() == 2.0

    def test_backoff_max_limit(self):
        """Test that backoff doesn't exceed backoff_max."""
        retry = Retry(
            total=10,
            backoff_factor=1.0,
            backoff_max=5.0,
            backoff_jitter=0.0,
        )

        for _ in range(10):
            try:
                retry = retry.increment(method="GET", error=ResponseError("500"))
            except MaxRetryError:
                pass
            backoff = retry.get_backoff_time()
            assert backoff <= 5.0

    def test_backoff_jitter_configured(self):
        """Test that backoff_jitter is correctly configured."""
        retry = Retry(
            total=3,
            backoff_jitter=0.2,
        )
        assert retry.backoff_jitter == 0.2


class TestHTTPAdapterExceptionMapping:
    """
    Tests for exception mapping from urllib3 to requests exceptions.

    These tests verify that HTTPAdapter correctly maps urllib3 exceptions
    to the appropriate requests exceptions.

    Exception Mapping Matrix:
    ┌─────────────────────────────────────────────────────────────────┐
    │ urllib3 Exception                    │ requests Exception         │
    ├─────────────────────────────────────────────────────────────────┤
    │ MaxRetryError(ResponseError)        │ RetryError                │
    │ MaxRetryError(ConnectTimeoutError)  │ ConnectTimeout            │
    │ MaxRetryError(NewConnectionError)   │ ConnectionError           │
    │ MaxRetryError(other)                 │ ConnectionError           │
    │ ReadTimeoutError                     │ ReadTimeout               │
    │ ProtocolError                        │ ConnectionError           │
    └─────────────────────────────────────────────────────────────────┘
    """

    @pytest.fixture
    def mock_session(self):
        """Create a mock session with a prepared request."""
        session = requests.Session()
        request = requests.Request("GET", "http://example.com/test")
        prepared = session.prepare_request(request)
        return session, prepared

    def test_max_retry_error_with_response_error_raises_retry_error(self, mock_session):
        """
        MaxRetryError with ResponseError reason → RetryError.

        This happens when HTTP status code retries are exhausted
        (e.g., 500, 502, 503, 429, etc.).
        """
        session, prepared = mock_session

        adapter = HTTPAdapter(max_retries=2)
        session.mount("http://", adapter)

        response_error = ResponseError("ResponseError: 500 Internal Server Error")
        max_retry_error = MaxRetryError(
            mock.MagicMock(),
            "http://example.com/test",
            reason=response_error,
        )

        with mock.patch.object(adapter, "get_connection_with_tls_context") as mock_get_conn:
            mock_conn = mock.MagicMock()
            mock_conn.urlopen = mock.MagicMock(side_effect=max_retry_error)
            mock_get_conn.return_value = mock_conn

            with pytest.raises(RetryError) as exc_info:
                session.send(prepared)

            assert isinstance(exc_info.value, RetryError)

    def test_max_retry_error_with_connect_timeout_raises_connect_timeout(self, mock_session):
        """
        MaxRetryError with ConnectTimeoutError reason → ConnectTimeout.

        This happens when connection timeout retries are exhausted.
        """
        session, prepared = mock_session

        adapter = HTTPAdapter(max_retries=2, retry_on_connect=True)
        session.mount("http://", adapter)

        connect_timeout_error = ConnectTimeoutError("Connection timed out")
        max_retry_error = MaxRetryError(
            mock.MagicMock(),
            "http://example.com/test",
            reason=connect_timeout_error,
        )

        with mock.patch.object(adapter, "get_connection_with_tls_context") as mock_get_conn:
            mock_conn = mock.MagicMock()
            mock_conn.urlopen = mock.MagicMock(side_effect=max_retry_error)
            mock_get_conn.return_value = mock_conn

            with pytest.raises(ConnectTimeout) as exc_info:
                session.send(prepared)

            assert isinstance(exc_info.value, ConnectTimeout)

    def test_max_retry_error_with_new_connection_error_raises_connection_error(self, mock_session):
        """
        MaxRetryError with NewConnectionError reason → ConnectionError.

        This happens when network connection retries are exhausted
        (e.g., connection refused, network down).
        """
        session, prepared = mock_session

        adapter = HTTPAdapter(max_retries=2, retry_on_connect=True)
        session.mount("http://", adapter)

        new_connection_error = NewConnectionError(
            "pool",
            "Failed to establish a new connection: [Errno 61] Connection refused",
        )
        max_retry_error = MaxRetryError(
            mock.MagicMock(),
            "http://example.com/test",
            reason=new_connection_error,
        )

        with mock.patch.object(adapter, "get_connection_with_tls_context") as mock_get_conn:
            mock_conn = mock.MagicMock()
            mock_conn.urlopen = mock.MagicMock(side_effect=max_retry_error)
            mock_get_conn.return_value = mock_conn

            with pytest.raises(ConnectionError) as exc_info:
                session.send(prepared)

            assert isinstance(exc_info.value, ConnectionError)

    def test_read_timeout_error_raises_read_timeout(self, mock_session):
        """
        ReadTimeoutError → ReadTimeout.

        This happens when the server accepts the connection but takes
        too long to send data.
        """
        session, prepared = mock_session

        adapter = HTTPAdapter(max_retries=0)
        session.mount("http://", adapter)

        read_timeout_error = ReadTimeoutError(
            "pool",
            "url",
            "Read timed out.",
        )

        with mock.patch.object(adapter, "get_connection_with_tls_context") as mock_get_conn:
            mock_conn = mock.MagicMock()
            mock_conn.urlopen = mock.MagicMock(side_effect=read_timeout_error)
            mock_get_conn.return_value = mock_conn

            with pytest.raises(ReadTimeout) as exc_info:
                session.send(prepared)

            assert isinstance(exc_info.value, ReadTimeout)

    def test_protocol_error_raises_connection_error(self, mock_session):
        """
        ProtocolError → ConnectionError.

        This happens when the connection is broken mid-request.
        """
        session, prepared = mock_session

        adapter = HTTPAdapter(max_retries=0)
        session.mount("http://", adapter)

        from urllib3.exceptions import ProtocolError

        protocol_error = ProtocolError("Connection aborted.")

        with mock.patch.object(adapter, "get_connection_with_tls_context") as mock_get_conn:
            mock_conn = mock.MagicMock()
            mock_conn.urlopen = mock.MagicMock(side_effect=protocol_error)
            mock_get_conn.return_value = mock_conn

            with pytest.raises(ConnectionError) as exc_info:
                session.send(prepared)

            assert isinstance(exc_info.value, ConnectionError)


class TestIntegration:
    """
    Integration tests for retry functionality.

    Tests:
    - Session + RetryConfig integration
    - Session + keyword arguments integration
    - Default values verification
    """

    def test_session_with_retry_config(self):
        """Test using RetryConfig with a Session."""
        s = requests.Session()
        config = RetryConfig(
            max_retries=3,
            backoff_factor=0.5,
            status_forcelist={500, 502, 503},
        )
        s.mount("http://", HTTPAdapter(retry_config=config))
        s.mount("https://", HTTPAdapter(retry_config=config))

        adapter = s.get_adapter("http://example.com")
        assert adapter.max_retries.total == 3
        assert adapter.max_retries.backoff_factor == 0.5

    def test_session_with_kwarg_retries(self):
        """Test using keyword arguments for retry configuration."""
        s = requests.Session()
        adapter = HTTPAdapter(
            max_retries=3,
            backoff_factor=0.5,
            backoff_jitter=0.1,
            status_forcelist={500, 502, 503, 504},
            retry_on_read=True,
        )
        s.mount("http://", adapter)

        http_adapter = s.get_adapter("http://example.com")
        assert http_adapter.max_retries.total == 3
        assert http_adapter.max_retries.backoff_factor == 0.5
        assert http_adapter.max_retries.backoff_jitter == 0.1
        assert http_adapter.max_retries.read == 3

    def test_404_not_in_default_status_forcelist(self):
        """Test that 404 is not in the default retry status codes."""
        config = RetryConfig(max_retries=3)
        retry = config.to_urllib3_retry()

        assert 404 not in retry.status_forcelist
        assert 400 not in retry.status_forcelist
        assert 401 not in retry.status_forcelist
        assert 403 not in retry.status_forcelist

    def test_429_and_503_in_default_status_forcelist(self):
        """Test that 429 and 503 are in the default retry status codes."""
        config = RetryConfig(max_retries=3)
        retry = config.to_urllib3_retry()

        assert 429 in retry.status_forcelist
        assert 408 in retry.status_forcelist
        assert 500 in retry.status_forcelist
        assert 502 in retry.status_forcelist
        assert 503 in retry.status_forcelist
        assert 504 in retry.status_forcelist

    def test_default_retry_on_read_is_false(self):
        """
        Test that retry_on_read is False by default.

        This is the safer default because read timeouts may indicate
        the server is already processing the request, and retrying
        could cause duplicate operations.
        """
        config = RetryConfig()
        assert config.retry_on_read is False

        adapter = HTTPAdapter(max_retries=3)
        assert adapter.max_retries.read == 0

    def test_default_retry_on_connect_is_true(self):
        """Test that retry_on_connect is True by default."""
        config = RetryConfig()
        assert config.retry_on_connect is True

        adapter = HTTPAdapter(max_retries=3)
        assert adapter.max_retries.connect == 3

    def test_default_allowed_methods_are_idempotent(self):
        """
        Test that default allowed methods are idempotent HTTP methods.

        By default, only idempotent methods are retried because
        non-idempotent methods like POST could cause duplicate
        operations if retried.
        """
        config = RetryConfig(max_retries=3)
        retry = config.to_urllib3_retry()

        assert "GET" in retry.allowed_methods
        assert "HEAD" in retry.allowed_methods
        assert "PUT" in retry.allowed_methods
        assert "DELETE" in retry.allowed_methods
        assert "OPTIONS" in retry.allowed_methods
        assert "TRACE" in retry.allowed_methods

    def test_custom_allowed_methods(self):
        """Test that custom allowed_methods is correctly applied."""
        config = RetryConfig(
            max_retries=3,
            allowed_methods={"GET", "POST"},
        )
        retry = config.to_urllib3_retry()

        assert retry.allowed_methods == {"GET", "POST"}

    def test_respect_retry_after_header_default(self):
        """Test that respect_retry_after_header is True by default."""
        config = RetryConfig(max_retries=3)
        retry = config.to_urllib3_retry()

        assert config.respect_retry_after_header is True
        assert retry.respect_retry_after_header is True

    def test_respect_retry_after_header_disabled(self):
        """Test that respect_retry_after_header can be disabled."""
        config = RetryConfig(
            max_retries=3,
            respect_retry_after_header=False,
        )
        retry = config.to_urllib3_retry()

        assert config.respect_retry_after_header is False
        assert retry.respect_retry_after_header is False
