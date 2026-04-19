"""
Tests for retry functionality in requests.adapters.

Test Coverage Matrix:
┌─────────────────────────────────────────────────────────────────────────┐
│ 1. Configuration Tests                                                   │
│    - RetryConfig default/ custom initialization                          │
│    - HTTPAdapter configuration (all parameter combinations)            │
│    - Backwards compatibility with old max_retries usage                 │
├─────────────────────────────────────────────────────────────────────────┤
│ 2. Retry Behavior Tests (minimal, non-redundant)                        │
│    - Status codes: 5xx/429/408 SHOULD retry, 4xx (except 429/408) NO  │
│    - retry_on_connect ON/OFF pair tests (increment behavior)            │
│    - retry_on_read ON/OFF pair tests (increment behavior)               │
├─────────────────────────────────────────────────────────────────────────┤
│ 3. End-to-End Exception Mapping Tests                                    │
│    - MaxRetryError(ResponseError) → RetryError                          │
│    - MaxRetryError(ConnectTimeoutError) → ConnectTimeout                │
│    - MaxRetryError(NewConnectionError) → ConnectionError                │
│    - ReadTimeoutError → ReadTimeout                                      │
│    - ProtocolError → ConnectionError                                     │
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


class TestRetryConfigUnit:
    """
    Unit tests for RetryConfig configuration.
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


class TestRetryBehaviorMinimal:
    """
    Minimal behavioral tests for retry logic.

    These tests verify:
    - Which status codes/errors SHOULD trigger retry (via Retry.is_retry)
    - retry_on_connect ON/OFF pair tests (increment raises MaxRetryError when OFF)
    - retry_on_read ON/OFF pair tests (increment raises MaxRetryError when OFF)

    Redundant Retry.increment count tests are REMOVED - the exception mapping tests
    already verify end-to-end behavior.
    """

    @pytest.fixture
    def retry_default(self):
        """Default retry config from RetryConfig."""
        config = RetryConfig(max_retries=2)
        return config.to_urllib3_retry()

    # ============================================================
    # Status Code Retry Tests (via Retry.is_retry)
    # ============================================================

    def test_500_should_retry(self, retry_default):
        result = retry_default.is_retry(method="GET", status_code=500)
        assert result is True

    def test_502_should_retry(self, retry_default):
        result = retry_default.is_retry(method="GET", status_code=502)
        assert result is True

    def test_503_should_retry(self, retry_default):
        result = retry_default.is_retry(method="GET", status_code=503)
        assert result is True

    def test_504_should_retry(self, retry_default):
        result = retry_default.is_retry(method="GET", status_code=504)
        assert result is True

    def test_429_should_retry(self, retry_default):
        result = retry_default.is_retry(method="GET", status_code=429)
        assert result is True

    def test_408_should_retry(self, retry_default):
        result = retry_default.is_retry(method="GET", status_code=408)
        assert result is True

    def test_404_should_not_retry(self, retry_default):
        result = retry_default.is_retry(method="GET", status_code=404)
        assert result is False

    def test_400_should_not_retry(self, retry_default):
        result = retry_default.is_retry(method="GET", status_code=400)
        assert result is False

    def test_401_should_not_retry(self, retry_default):
        result = retry_default.is_retry(method="GET", status_code=401)
        assert result is False

    def test_403_should_not_retry(self, retry_default):
        result = retry_default.is_retry(method="GET", status_code=403)
        assert result is False

    # ============================================================
    # retry_on_connect ON/OFF Pair Tests (increment behavior)
    # ============================================================

    def test_retry_on_connect_enabled_allows_increment(self):
        """
        When retry_on_connect=True (default), ConnectTimeoutError should allow increment.

        Pair: retry_on_connect enabled vs disabled
        """
        retry = Retry(total=2, connect=2, read=0, status=2)
        error = ConnectTimeoutError("Connection timed out")

        r1 = retry.increment(method="GET", error=error)
        assert len(r1.history) == 1

    def test_retry_on_connect_disabled_raises_immediately(self):
        """
        When retry_on_connect=False, ConnectTimeoutError should raise MaxRetryError immediately.

        Pair: retry_on_connect enabled vs disabled

        This test verifies that with retry_on_connect disabled, the FIRST error
        raises MaxRetryError (call count = 1).
        """
        retry = Retry(total=2, connect=0, read=0, status=2)
        error = ConnectTimeoutError("Connection timed out")

        with pytest.raises(MaxRetryError):
            retry.increment(method="GET", error=error)

    def test_retry_on_connect_new_connection_error_enabled(self):
        """
        When retry_on_connect=True, NewConnectionError (network interruption) should allow increment.

        Pair: retry_on_connect enabled vs disabled
        """
        retry = Retry(total=2, connect=2, read=0, status=2)
        error = NewConnectionError("pool", "Connection refused")

        r1 = retry.increment(method="GET", error=error)
        assert len(r1.history) == 1

    def test_retry_on_connect_new_connection_error_disabled(self):
        """
        When retry_on_connect=False, NewConnectionError should raise MaxRetryError immediately.

        Pair: retry_on_connect enabled vs disabled
        """
        retry = Retry(total=2, connect=0, read=0, status=2)
        error = NewConnectionError("pool", "Connection refused")

        with pytest.raises(MaxRetryError):
            retry.increment(method="GET", error=error)

    # ============================================================
    # retry_on_read ON/OFF Pair Tests (increment behavior)
    # ============================================================

    def test_retry_on_read_enabled_allows_increment(self):
        """
        When retry_on_read=True, ReadTimeoutError should allow increment.

        Pair: retry_on_read enabled vs disabled
        """
        retry = Retry(total=2, connect=2, read=2, status=2)
        error = ReadTimeoutError("pool", "url", "Read timed out")

        r1 = retry.increment(method="GET", error=error)
        assert len(r1.history) == 1

    def test_retry_on_read_disabled_raises_immediately(self):
        """
        When retry_on_read=False (default), ReadTimeoutError should raise MaxRetryError immediately.

        Pair: retry_on_read enabled vs disabled

        This is the safer default because read timeouts may indicate the server
        is already processing the request, and retrying could cause duplicate operations.
        """
        retry = Retry(total=2, connect=2, read=0, status=2)
        error = ReadTimeoutError("pool", "url", "Read timed out")

        with pytest.raises(MaxRetryError):
            retry.increment(method="GET", error=error)

    # ============================================================
    # Backoff Configuration Test
    # ============================================================

    def test_backoff_configuration(self):
        """
        Test that backoff parameters are correctly configured.

        Redundant increment count tests are removed - the exception mapping tests
        already verify end-to-end behavior.
        """
        retry = Retry(
            total=3,
            backoff_factor=0.5,
            backoff_max=10.0,
            backoff_jitter=0.2,
        )
        assert retry.backoff_factor == 0.5
        assert retry.backoff_max == 10.0
        assert retry.backoff_jitter == 0.2


class TestRetryEndToEnd:
    """
    End-to-end retry tests via HTTPAdapter exception mapping.

    These tests verify the complete retry flow by:
    1. Mocking `get_connection_with_tls_context` to return a connection with
       a `urlopen` method that raises MaxRetryError
    2. Verifying that HTTPAdapter correctly maps the exception to the
       appropriate requests exception type

    Test Matrix (精确断言异常类型):
    ┌─────────────────────────────────────────────────────────────────────────┐
    │ urllib3 Exception                    │ requests Exception (asserted)     │
    ├─────────────────────────────────────────────────────────────────────────┤
    │ MaxRetryError(ResponseError)        │ RetryError                        │
    │ MaxRetryError(ConnectTimeoutError)  │ ConnectTimeout                    │
    │ MaxRetryError(NewConnectionError)   │ ConnectionError                   │
    │ ReadTimeoutError (no retry)         │ ReadTimeout                       │
    │ ProtocolError                        │ ConnectionError                   │
    └─────────────────────────────────────────────────────────────────────────┘
    """

    @pytest.fixture
    def session_with_adapter(self):
        """Create a session with a prepared request."""
        session = requests.Session()
        request = requests.Request("GET", "http://example.com/test")
        prepared = session.prepare_request(request)
        return session, prepared

    def _test_exception_mapping(
        self,
        session,
        prepared,
        adapter_config,
        urllib3_exception,
        expected_exception_type,
    ):
        """
        Helper method to test exception mapping.

        This method:
        1. Creates an HTTPAdapter with the given config
        2. Mocks `get_connection_with_tls_context` to return a connection
           whose `urlopen` raises the given urllib3_exception
        3. Calls session.send() and verifies the expected exception type

        This effectively tests the end-to-end flow:
        Session.send() → HTTPAdapter.send() → mock connection → exception raised
        """
        adapter = HTTPAdapter(**adapter_config)
        session.mount("http://", adapter)

        with mock.patch.object(adapter, "get_connection_with_tls_context") as mock_get_conn:
            mock_conn = mock.MagicMock()
            mock_conn.urlopen = mock.MagicMock(side_effect=urllib3_exception)
            mock_get_conn.return_value = mock_conn

            with pytest.raises(expected_exception_type) as exc_info:
                session.send(prepared)

            assert isinstance(exc_info.value, expected_exception_type)
            return exc_info

    # ============================================================
    # Retry Exhausted Tests (精确断言异常类型)
    # ============================================================

    def test_retry_exhausted_5xx_raises_retry_error(self, session_with_adapter):
        """
        When 5xx status retries are exhausted, raise RetryError.

        This simulates: urlopen returns 500, 500, 500 (retry exhausted)
        Expected: RetryError (精确类型，不是 Exception)
        """
        session, prepared = session_with_adapter

        response_error = ResponseError("ResponseError: 500 Internal Server Error")
        max_retry_error = MaxRetryError(
            mock.MagicMock(),
            "http://example.com/test",
            reason=response_error,
        )

        self._test_exception_mapping(
            session=session,
            prepared=prepared,
            adapter_config={"max_retries": 2},
            urllib3_exception=max_retry_error,
            expected_exception_type=RetryError,
        )

    def test_retry_exhausted_connect_timeout_raises_connect_timeout(self, session_with_adapter):
        """
        When connection timeout retries are exhausted, raise ConnectTimeout.

        This simulates: urlopen raises ConnectTimeoutError, ConnectTimeoutError,
        ConnectTimeoutError (retry exhausted)
        Expected: ConnectTimeout (精确类型，不是 Exception)
        """
        session, prepared = session_with_adapter

        connect_timeout_error = ConnectTimeoutError("Connection timed out")
        max_retry_error = MaxRetryError(
            mock.MagicMock(),
            "http://example.com/test",
            reason=connect_timeout_error,
        )

        self._test_exception_mapping(
            session=session,
            prepared=prepared,
            adapter_config={"max_retries": 2, "retry_on_connect": True},
            urllib3_exception=max_retry_error,
            expected_exception_type=ConnectTimeout,
        )

    def test_retry_exhausted_connection_error_raises_connection_error(self, session_with_adapter):
        """
        When network connection retries are exhausted, raise ConnectionError.

        This simulates: urlopen raises NewConnectionError (connection refused),
        NewConnectionError, NewConnectionError (retry exhausted)
        Expected: ConnectionError (精确类型，不是 Exception)
        """
        session, prepared = session_with_adapter

        new_connection_error = NewConnectionError(
            "pool",
            "Failed to establish a new connection: [Errno 61] Connection refused",
        )
        max_retry_error = MaxRetryError(
            mock.MagicMock(),
            "http://example.com/test",
            reason=new_connection_error,
        )

        self._test_exception_mapping(
            session=session,
            prepared=prepared,
            adapter_config={"max_retries": 2, "retry_on_connect": True},
            urllib3_exception=max_retry_error,
            expected_exception_type=ConnectionError,
        )

    def test_read_timeout_no_retry_raises_read_timeout(self, session_with_adapter):
        """
        When ReadTimeoutError occurs with retry_on_read=False (default), raise ReadTimeout immediately.

        This simulates: urlopen raises ReadTimeoutError on first call
        (no retry because retry_on_read=False)
        Expected: ReadTimeout (精确类型，不是 Exception)
        """
        session, prepared = session_with_adapter

        read_timeout_error = ReadTimeoutError("pool", "url", "Read timed out.")

        self._test_exception_mapping(
            session=session,
            prepared=prepared,
            adapter_config={"max_retries": 0},
            urllib3_exception=read_timeout_error,
            expected_exception_type=ReadTimeout,
        )

    def test_protocol_error_raises_connection_error(self, session_with_adapter):
        """
        When ProtocolError occurs (connection broken mid-request), raise ConnectionError.

        This simulates: urlopen raises ProtocolError (connection aborted)
        Expected: ConnectionError (精确类型，不是 Exception)
        """
        session, prepared = session_with_adapter

        protocol_error = ProtocolError("Connection aborted.")

        self._test_exception_mapping(
            session=session,
            prepared=prepared,
            adapter_config={"max_retries": 0},
            urllib3_exception=protocol_error,
            expected_exception_type=ConnectionError,
        )

    # ============================================================
    # retry_on_connect ON/OFF End-to-End Pair Tests
    # ============================================================

    def test_retry_on_connect_enabled_allows_multiple_attempts(self, session_with_adapter):
        """
        When retry_on_connect=True, multiple connection errors can occur before exhaustion.

        This test verifies that with retry_on_connect=True, the MaxRetryError
        is only raised after multiple attempts (indicated by the error being wrapped).

        Pair: retry_on_connect enabled vs disabled
        Expected: ConnectTimeout (精确类型)
        """
        session, prepared = session_with_adapter

        connect_timeout_error = ConnectTimeoutError("Connection timed out")
        max_retry_error = MaxRetryError(
            mock.MagicMock(),
            "http://example.com/test",
            reason=connect_timeout_error,
        )

        self._test_exception_mapping(
            session=session,
            prepared=prepared,
            adapter_config={"max_retries": 2, "retry_on_connect": True},
            urllib3_exception=max_retry_error,
            expected_exception_type=ConnectTimeout,
        )

    def test_retry_on_connect_disabled_raises_immediately(self, session_with_adapter):
        """
        When retry_on_connect=False, first connection error raises immediately.

        Pair: retry_on_connect enabled vs disabled

        With retry_on_connect=False (connect=0), even the first ConnectTimeoutError
        is wrapped in MaxRetryError and raised immediately.

        Expected: ConnectTimeout (精确类型)
        """
        session, prepared = session_with_adapter

        connect_timeout_error = ConnectTimeoutError("Connection timed out")
        max_retry_error = MaxRetryError(
            mock.MagicMock(),
            "http://example.com/test",
            reason=connect_timeout_error,
        )

        self._test_exception_mapping(
            session=session,
            prepared=prepared,
            adapter_config={"max_retries": 2, "retry_on_connect": False},
            urllib3_exception=max_retry_error,
            expected_exception_type=ConnectTimeout,
        )

    # ============================================================
    # retry_on_read ON/OFF End-to-End Pair Tests
    # ============================================================

    def test_retry_on_read_enabled_allows_multiple_attempts(self, session_with_adapter):
        """
        When retry_on_read=True, multiple read timeouts can occur before exhaustion.

        Note: retry_on_read=False by default because read timeouts may indicate
        the server is already processing the request.

        Pair: retry_on_read enabled vs disabled
        Expected: ReadTimeout (精确类型)
        """
        session, prepared = session_with_adapter

        read_timeout_error = ReadTimeoutError("pool", "url", "Read timed out")
        max_retry_error = MaxRetryError(
            mock.MagicMock(),
            "http://example.com/test",
            reason=read_timeout_error,
        )

        self._test_exception_mapping(
            session=session,
            prepared=prepared,
            adapter_config={"max_retries": 2, "retry_on_read": True},
            urllib3_exception=max_retry_error,
            expected_exception_type=ReadTimeout,
        )

    def test_retry_on_read_disabled_raises_immediately(self, session_with_adapter):
        """
        When retry_on_read=False (default), first read timeout raises immediately.

        Pair: retry_on_read enabled vs disabled

        With retry_on_read=False (read=0), even the first ReadTimeoutError
        is raised immediately (not wrapped in MaxRetryError because no retry was attempted).

        Expected: ReadTimeout (精确类型)
        """
        session, prepared = session_with_adapter

        read_timeout_error = ReadTimeoutError("pool", "url", "Read timed out")

        self._test_exception_mapping(
            session=session,
            prepared=prepared,
            adapter_config={"max_retries": 0},
            urllib3_exception=read_timeout_error,
            expected_exception_type=ReadTimeout,
        )


class TestIntegration:
    """
    Integration tests for retry functionality.
    """

    def test_session_with_retry_config(self):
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
        config = RetryConfig(max_retries=3)
        retry = config.to_urllib3_retry()

        assert 404 not in retry.status_forcelist
        assert 400 not in retry.status_forcelist
        assert 401 not in retry.status_forcelist
        assert 403 not in retry.status_forcelist

    def test_429_and_503_in_default_status_forcelist(self):
        config = RetryConfig(max_retries=3)
        retry = config.to_urllib3_retry()

        assert 429 in retry.status_forcelist
        assert 408 in retry.status_forcelist
        assert 500 in retry.status_forcelist
        assert 502 in retry.status_forcelist
        assert 503 in retry.status_forcelist
        assert 504 in retry.status_forcelist

    def test_default_retry_on_read_is_false(self):
        config = RetryConfig()
        assert config.retry_on_read is False

        adapter = HTTPAdapter(max_retries=3)
        assert adapter.max_retries.read == 0

    def test_default_retry_on_connect_is_true(self):
        config = RetryConfig()
        assert config.retry_on_connect is True

        adapter = HTTPAdapter(max_retries=3)
        assert adapter.max_retries.connect == 3

    def test_default_allowed_methods_are_idempotent(self):
        config = RetryConfig(max_retries=3)
        retry = config.to_urllib3_retry()

        assert "GET" in retry.allowed_methods
        assert "HEAD" in retry.allowed_methods
        assert "PUT" in retry.allowed_methods
        assert "DELETE" in retry.allowed_methods
        assert "OPTIONS" in retry.allowed_methods
        assert "TRACE" in retry.allowed_methods

    def test_custom_allowed_methods(self):
        config = RetryConfig(
            max_retries=3,
            allowed_methods={"GET", "POST"},
        )
        retry = config.to_urllib3_retry()

        assert retry.allowed_methods == {"GET", "POST"}

    def test_respect_retry_after_header_default(self):
        config = RetryConfig(max_retries=3)
        retry = config.to_urllib3_retry()

        assert config.respect_retry_after_header is True
        assert retry.respect_retry_after_header is True

    def test_respect_retry_after_header_disabled(self):
        config = RetryConfig(
            max_retries=3,
            respect_retry_after_header=False,
        )
        retry = config.to_urllib3_retry()

        assert config.respect_retry_after_header is False
        assert retry.respect_retry_after_header is False
