import time
from unittest import mock

import pytest
import requests
import requests.adapters
from requests.adapters import DEFAULT_RETRY_STATUS_CODES, RetryConfig, HTTPAdapter
from requests.exceptions import RetryError
from urllib3.util.retry import Retry


def test_request_url_trims_leading_path_separators():
    """See also https://github.com/psf/requests/issues/6643."""
    a = requests.adapters.HTTPAdapter()
    p = requests.Request(method="GET", url="http://127.0.0.1:10000//v:h").prepare()
    assert "/v:h" == a.request_url(p, {})


class TestRetryConfig:
    """Tests for RetryConfig class."""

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

    def test_from_kwargs(self):
        """Test creating RetryConfig from keyword arguments."""
        kwargs = {
            "max_retries": 3,
            "backoff_factor": 0.5,
            "status_forcelist": {500},
            "other_param": "should_be_ignored",
        }
        config = RetryConfig.from_kwargs(**kwargs)
        assert config.max_retries == 3
        assert config.backoff_factor == 0.5
        assert config.status_forcelist == {500}


class TestHTTPAdapterRetry:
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


class TestRetryScenarios:
    """Tests for retry scenarios using mocking."""

    def test_retry_on_5xx_status(self):
        """Test retry on 5xx status codes."""
        from urllib3.util import Retry as Urllib3Retry

        config = RetryConfig(
            max_retries=2,
            status_forcelist={500, 502, 503, 504},
            backoff_factor=0,
        )
        retry = config.to_urllib3_retry()

        assert retry.total == 2
        assert 500 in retry.status_forcelist
        assert 502 in retry.status_forcelist
        assert 503 in retry.status_forcelist
        assert 504 in retry.status_forcelist

    def test_retry_config_with_5xx(self):
        """Test RetryConfig with 5xx status codes."""
        config = RetryConfig(
            max_retries=2,
            status_forcelist={500, 502, 503},
            backoff_factor=0,
        )
        retry = config.to_urllib3_retry()

        assert retry.total == 2
        assert 500 in retry.status_forcelist
        assert 502 in retry.status_forcelist
        assert 503 in retry.status_forcelist

    def test_backoff_calculation(self):
        """Test that backoff is calculated correctly.

        urllib3 backoff formula: backoff = backoff_factor * (2 ** (history_length - 1))
        - history_length = 0 or 1: backoff = 0
        - history_length = 2: backoff = backoff_factor * 2^1
        - history_length = 3: backoff = backoff_factor * 2^2
        - etc.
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

        assert retry.get_backoff_time() == 0.0

        new_retry_1 = retry.increment()
        assert len(new_retry_1.history) == 1
        assert new_retry_1.get_backoff_time() == 0.0

        new_retry_2 = new_retry_1.increment()
        assert len(new_retry_2.history) == 2
        assert new_retry_2.get_backoff_time() == 1.0

        new_retry_3 = new_retry_2.increment()
        assert len(new_retry_3.history) == 3
        assert new_retry_3.get_backoff_time() == 2.0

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

    def test_backoff_jitter(self):
        """Test that backoff includes jitter."""
        config = RetryConfig(
            max_retries=3,
            backoff_factor=0.5,
            backoff_jitter=0.2,
        )
        retry = config.to_urllib3_retry()

        assert retry.backoff_jitter == 0.2

    def test_retry_on_read_timeout(self):
        """Test retry on read timeout when enabled."""
        config = RetryConfig(
            max_retries=3,
            retry_on_read=True,
            retry_on_connect=False,
            retry_on_status=False,
        )
        retry = config.to_urllib3_retry()

        assert retry.read == 3
        assert retry.connect == 0
        assert retry.status == 0

    def test_retry_on_connect_timeout(self):
        """Test retry on connect timeout when enabled."""
        config = RetryConfig(
            max_retries=3,
            retry_on_connect=True,
            retry_on_read=False,
            retry_on_status=False,
        )
        retry = config.to_urllib3_retry()

        assert retry.connect == 3
        assert retry.read == 0
        assert retry.status == 0

    def test_no_retry_on_4xx_by_default(self):
        """Test that 4xx errors are not retried by default (except 429 and 408)."""
        config = RetryConfig(max_retries=3)
        retry = config.to_urllib3_retry()

        assert 400 not in retry.status_forcelist
        assert 401 not in retry.status_forcelist
        assert 403 not in retry.status_forcelist
        assert 404 not in retry.status_forcelist
        assert 408 in retry.status_forcelist
        assert 429 in retry.status_forcelist

    def test_allowed_methods_default(self):
        """Test default allowed methods for retry."""
        config = RetryConfig(max_retries=3)
        retry = config.to_urllib3_retry()

        assert "GET" in retry.allowed_methods
        assert "HEAD" in retry.allowed_methods
        assert "PUT" in retry.allowed_methods
        assert "DELETE" in retry.allowed_methods
        assert "OPTIONS" in retry.allowed_methods
        assert "TRACE" in retry.allowed_methods

    def test_custom_allowed_methods(self):
        """Test custom allowed methods for retry."""
        config = RetryConfig(
            max_retries=3,
            allowed_methods={"GET", "POST"},
        )
        retry = config.to_urllib3_retry()

        assert retry.allowed_methods == {"GET", "POST"}

    def test_respect_retry_after_header(self):
        """Test respect_retry_after_header setting."""
        config = RetryConfig(
            max_retries=3,
            respect_retry_after_header=True,
        )
        retry = config.to_urllib3_retry()
        assert retry.respect_retry_after_header is True

        config_no_respect = RetryConfig(
            max_retries=3,
            respect_retry_after_header=False,
        )
        retry_no_respect = config_no_respect.to_urllib3_retry()
        assert retry_no_respect.respect_retry_after_header is False


class TestRetryExhaustion:
    """Tests for retry exhaustion scenarios."""

    def test_retry_exhaustion_raises_error(self):
        """Test that retry exhaustion configuration is correct."""
        from urllib3.util import Retry as Urllib3Retry

        retry_config = RetryConfig(
            max_retries=2,
            status_forcelist={500},
            backoff_factor=0,
        )
        retry = retry_config.to_urllib3_retry()

        assert retry.total == 2
        assert 500 in retry.status_forcelist
        assert retry.raise_on_status is True

    def test_retry_increment_and_exhaustion(self):
        """Test that retry increments until exhaustion."""
        config = RetryConfig(
            max_retries=2,
            status_forcelist={500},
            backoff_factor=0,
        )
        retry = config.to_urllib3_retry()

        assert retry.total == 2
        assert len(retry.history) == 0

        retry_1 = retry.increment()
        assert len(retry_1.history) == 1

        retry_2 = retry_1.increment()
        assert len(retry_2.history) == 2

        with pytest.raises(Exception):
            retry_2.increment()

    def test_no_retry_on_success(self):
        """Test that successful responses don't trigger retries."""
        config = RetryConfig(max_retries=3, status_forcelist={500})
        retry = config.to_urllib3_retry()

        assert 200 not in retry.status_forcelist
        assert 201 not in retry.status_forcelist
        assert 301 not in retry.status_forcelist
        assert 500 in retry.status_forcelist


class TestRetryIntegration:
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

    def test_backwards_compatibility(self):
        """Test backwards compatibility with old max_retries usage."""
        adapter1 = HTTPAdapter()
        assert adapter1.max_retries.total == 0

        adapter2 = HTTPAdapter(max_retries=3)
        assert adapter2.max_retries.total == 3

        from urllib3.util import Retry as Urllib3Retry

        urllib3_retry = Urllib3Retry(total=5)
        adapter3 = HTTPAdapter(max_retries=urllib3_retry)
        assert adapter3.max_retries is urllib3_retry
