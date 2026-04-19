import pytest
from unittest import mock

import requests
from requests.adapters import (
    DEFAULT_RETRY_STATUS_CODES,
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
    """Unit tests for RetryConfig configuration."""

    def test_default_initialization(self):
        """Test default RetryConfig initialization."""
        config = RetryConfig()
        assert config.max_retries == 0
        assert config.retry_on_connect is True
        assert config.retry_on_read is False
        assert config.retry_on_status is True
        assert config.status_forcelist == DEFAULT_RETRY_STATUS_CODES
        assert config.backoff_factor == 0.0
        assert config.backoff_max == 120.0
        assert config.backoff_jitter == 0.0

    def test_custom_initialization(self):
        """Test custom RetryConfig initialization."""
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
        """Test converting RetryConfig with zero retries to urllib3 Retry."""
        config = RetryConfig(max_retries=0)
        retry = config.to_urllib3_retry()
        assert isinstance(retry, Retry)
        assert retry.total == 0
        assert retry.read is False

    def test_to_urllib3_retry_with_retries(self):
        """Test converting RetryConfig with retries to urllib3 Retry."""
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
        """Test that disabled retry types result in zero retries."""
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
    """Tests for HTTPAdapter retry configuration."""

    def test_default_no_retry(self):
        """Test that default HTTPAdapter has no retries."""
        adapter = HTTPAdapter()
        assert adapter.max_retries.total == 0

    def test_with_max_retries_int(self):
        """Test HTTPAdapter with max_retries as integer."""
        adapter = HTTPAdapter(max_retries=3)
        assert adapter.max_retries.total == 3

    def test_with_max_retries_urllib3_retry(self):
        """Test HTTPAdapter with urllib3 Retry object."""
        urllib3_retry = Retry(total=5, status_forcelist=[500])
        adapter = HTTPAdapter(max_retries=urllib3_retry)
        assert adapter.max_retries is urllib3_retry

    def test_with_retry_config(self):
        """Test HTTPAdapter with RetryConfig."""
        config = RetryConfig(max_retries=3, backoff_factor=0.5)
        adapter = HTTPAdapter(retry_config=config)
        assert adapter.max_retries.total == 3
        assert adapter.max_retries.backoff_factor == 0.5

    def test_retry_config_takes_precedence(self):
        """Test that retry_config takes precedence over max_retries."""
        config = RetryConfig(max_retries=5)
        adapter = HTTPAdapter(max_retries=2, retry_config=config)
        assert adapter.max_retries.total == 5

    def test_with_backoff_parameters(self):
        """Test HTTPAdapter with backoff parameters."""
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
        """Test HTTPAdapter with custom status_forcelist."""
        adapter = HTTPAdapter(
            max_retries=3,
            status_forcelist={500, 502, 503, 504},
        )
        assert adapter.max_retries.status_forcelist == {500, 502, 503, 504}

    def test_with_retry_on_read_enabled(self):
        """Test HTTPAdapter with retry_on_read enabled."""
        adapter = HTTPAdapter(max_retries=3, retry_on_read=True)
        assert adapter.max_retries.read == 3

    def test_with_retry_on_connect_disabled(self):
        """Test HTTPAdapter with retry_on_connect disabled."""
        adapter = HTTPAdapter(max_retries=3, retry_on_connect=False)
        assert adapter.max_retries.connect == 0

    def test_zero_max_retries_disables_retries(self):
        """Test that max_retries=0 disables all retries."""
        adapter = HTTPAdapter(max_retries=0)
        assert adapter.max_retries.total == 0
        assert adapter.max_retries.read is False

    def test_negative_max_retries_disables_retries(self):
        """Test that negative max_retries disables all retries."""
        adapter = HTTPAdapter(max_retries=-1)
        assert adapter.max_retries.total == 0

    def test_backwards_compatibility(self):
        """Test backwards compatibility with old max_retries usage."""
        adapter1 = HTTPAdapter()
        assert adapter1.max_retries.total == 0

        adapter2 = HTTPAdapter(max_retries=3)
        assert adapter2.max_retries.total == 3

        urllib3_retry = Retry(total=5)
        adapter3 = HTTPAdapter(max_retries=urllib3_retry)
        assert adapter3.max_retries is urllib3_retry


class TestRetryBehavior:
    """Tests for retry behavior configuration.

    These tests verify that the retry configuration is correctly translated
    into urllib3 Retry objects with the expected settings.
    """

    def test_5xx_status_in_default_forcelist(self):
        """Test that 5xx status codes are in the default retry list."""
        config = RetryConfig(max_retries=3)
        retry = config.to_urllib3_retry()

        assert 500 in retry.status_forcelist
        assert 502 in retry.status_forcelist
        assert 503 in retry.status_forcelist
        assert 504 in retry.status_forcelist

    def test_404_not_in_default_forcelist(self):
        """Test that 404 is NOT in the default retry list."""
        config = RetryConfig(max_retries=3)
        retry = config.to_urllib3_retry()

        assert 404 not in retry.status_forcelist
        assert 400 not in retry.status_forcelist
        assert 401 not in retry.status_forcelist
        assert 403 not in retry.status_forcelist

    def test_429_in_default_forcelist(self):
        """Test that 429 (Too Many Requests) is in the default retry list."""
        config = RetryConfig(max_retries=3)
        retry = config.to_urllib3_retry()

        assert 429 in retry.status_forcelist
        assert 408 in retry.status_forcelist

    def test_custom_status_forcelist(self):
        """Test that custom status_forcelist is correctly applied."""
        config = RetryConfig(
            max_retries=3,
            status_forcelist={429, 503},
        )
        retry = config.to_urllib3_retry()

        assert 429 in retry.status_forcelist
        assert 503 in retry.status_forcelist
        assert 500 not in retry.status_forcelist
        assert 502 not in retry.status_forcelist

    def test_retry_on_connect_enabled_by_default(self):
        """Test that retry_on_connect is enabled by default."""
        config = RetryConfig(max_retries=3)
        retry = config.to_urllib3_retry()

        assert config.retry_on_connect is True
        assert retry.connect == 3

    def test_retry_on_connect_disabled(self):
        """Test that retry_on_connect=False disables connect retries."""
        config = RetryConfig(
            max_retries=3,
            retry_on_connect=False,
        )
        retry = config.to_urllib3_retry()

        assert config.retry_on_connect is False
        assert retry.connect == 0

    def test_retry_on_read_disabled_by_default(self):
        """Test that retry_on_read is disabled by default.

        This is the safer default because read timeouts may indicate
        the server is already processing the request, and retrying
        could cause duplicate operations.
        """
        config = RetryConfig(max_retries=3)
        retry = config.to_urllib3_retry()

        assert config.retry_on_read is False
        assert retry.read == 0

    def test_retry_on_read_enabled(self):
        """Test that retry_on_read=True enables read retries."""
        config = RetryConfig(
            max_retries=3,
            retry_on_read=True,
        )
        retry = config.to_urllib3_retry()

        assert config.retry_on_read is True
        assert retry.read == 3

    def test_backoff_calculation_logic(self):
        """Test that backoff configuration is correctly applied.

        urllib3 backoff formula: backoff = backoff_factor * (2 ** (history_length - 1))
        - history_length = 0 or 1: backoff = 0
        - history_length = 2: backoff = backoff_factor * 2^1
        - history_length = 3: backoff = backoff_factor * 2^2
        """
        config = RetryConfig(
            max_retries=3,
            backoff_factor=0.5,
            backoff_max=10.0,
            backoff_jitter=0.0,
        )
        retry = config.to_urllib3_retry()

        assert retry.backoff_factor == 0.5
        assert retry.backoff_max == 10.0
        assert retry.backoff_jitter == 0.0

        assert retry.get_backoff_time() == 0.0

        retry_1 = retry.increment()
        assert len(retry_1.history) == 1
        assert retry_1.get_backoff_time() == 0.0

        retry_2 = retry_1.increment()
        assert len(retry_2.history) == 2
        assert retry_2.get_backoff_time() == 1.0

        retry_3 = retry_2.increment()
        assert len(retry_3.history) == 3
        assert retry_3.get_backoff_time() == 2.0

    def test_backoff_max_limit(self):
        """Test that backoff doesn't exceed backoff_max."""
        config = RetryConfig(
            max_retries=10,
            backoff_factor=1.0,
            backoff_max=5.0,
            backoff_jitter=0.0,
        )
        retry = config.to_urllib3_retry()

        for _ in range(10):
            retry = retry.increment()
            backoff = retry.get_backoff_time()
            assert backoff <= 5.0

    def test_backoff_jitter_configured(self):
        """Test that backoff_jitter is correctly configured."""
        config = RetryConfig(
            max_retries=3,
            backoff_jitter=0.2,
        )
        retry = config.to_urllib3_retry()

        assert retry.backoff_jitter == 0.2


class TestExceptionMapping:
    """Tests for exception mapping from urllib3 to requests exceptions.

    These tests verify that HTTPAdapter correctly maps urllib3 exceptions
    to the appropriate requests exceptions.
    """

    @pytest.fixture
    def mock_session(self):
        """Create a mock session with a prepared request."""
        session = requests.Session()
        request = requests.Request("GET", "http://example.com/test")
        prepared = session.prepare_request(request)
        return session, prepared

    def test_max_retry_error_with_response_error_raises_retry_error(self, mock_session):
        """Test that MaxRetryError with ResponseError raises RetryError.

        This happens when HTTP status code retries are exhausted.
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
        """Test that MaxRetryError with ConnectTimeoutError raises ConnectTimeout."""
        session, prepared = mock_session

        adapter = HTTPAdapter(max_retries=2, retry_on_connect=True)
        session.mount("http://", adapter)

        connect_timeout_error = ConnectTimeoutError(
            "Connection timed out",
        )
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
        """Test that MaxRetryError with NewConnectionError raises ConnectionError."""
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
        """Test that ReadTimeoutError raises ReadTimeout."""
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
        """Test that ProtocolError raises ConnectionError."""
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
    """Integration tests for retry functionality."""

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
        """Test that retry_on_read is False by default."""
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

    def test_all_methods_available_for_retry(self):
        """Test that default allowed methods include idempotent HTTP methods."""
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
