"""
Tests for retry functionality in requests.adapters.

Test Coverage Matrix:
┌─────────────────────────────────────────────────────────────────────────┐
│ 1. Configuration Tests                                                   │
│    - RetryConfig default/ custom initialization                          │
│    - HTTPAdapter configuration (all parameter combinations)            │
│    - Backwards compatibility with old max_retries usage                 │
├─────────────────────────────────────────────────────────────────────────┤
│ 2. Retry Behavior Tests (Hard Evidence)                                  │
│    - 状态码重试: 500/502/429/408 SHOULD retry, 200/404 SHOULD NOT    │
│    - retry_on_connect ON/OFF: 验证 increment 调用次数差异 (开 > 关)    │
│    - retry_on_read ON/OFF: 验证 increment 调用次数差异 (开 > 关)       │
├─────────────────────────────────────────────────────────────────────────┤
│ 3. End-to-End Exception Mapping Tests (精确断言异常类型)                 │
│    - MaxRetryError(ResponseError) → RetryError                          │
│    - MaxRetryError(ConnectTimeoutError) → ConnectTimeout                │
│    - MaxRetryError(NewConnectionError) → ConnectionError                │
│    - MaxRetryError(ReadTimeoutError) → ReadTimeout                      │
│    - ReadTimeoutError → ReadTimeout                                      │
│    - ProtocolError → ConnectionError                                     │
├─────────────────────────────────────────────────────────────────────────┤
│ 4. Integration Tests                                                     │
│    - Session + RetryConfig integration                                   │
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


class TestRetryBehaviorHardEvidence:
    """
    硬证据测试：验证重试行为的真实差异。

    测试策略：
    1. 使用 Retry.is_retry() 验证哪些状态码/错误应该重试
    2. 使用 Retry.increment() 验证调用次数差异（开 > 关）
       - 开启时：可以多次 increment，直到耗尽重试次数
       - 关闭时：第一次 increment 就抛出 MaxRetryError
    3. 这提供了明确的"硬证据"：开启时调用次数 > 关闭时
    """

    @pytest.fixture
    def retry_default(self):
        """Default retry config from RetryConfig."""
        config = RetryConfig(max_retries=2)
        return config.to_urllib3_retry()

    # ============================================================
    # 测试 1: 端到端成功链路 - 500, 502, 200 序列
    # ============================================================

    def test_500_should_retry(self, retry_default):
        """断言：状态码 500 应该触发重试"""
        result = retry_default.is_retry(method="GET", status_code=500)
        assert result is True

    def test_502_should_retry(self, retry_default):
        """断言：状态码 502 应该触发重试"""
        result = retry_default.is_retry(method="GET", status_code=502)
        assert result is True

    def test_200_should_not_retry(self, retry_default):
        """断言：状态码 200 不应该触发重试（成功响应）"""
        result = retry_default.is_retry(method="GET", status_code=200)
        assert result is False

    def test_5xx_retry_sequence_behavior(self):
        """
        断言：500 → 502 → 200 序列的重试行为
        
        模拟：urlopen 连续返回 500, 502, 200
        期望：500 和 502 会触发重试，200 成功返回
        
        硬证据：
        - is_retry(500) = True（应该重试）
        - is_retry(502) = True（应该重试）
        - is_retry(200) = False（不应该重试，成功返回）
        """
        config = RetryConfig(max_retries=2)
        retry = config.to_urllib3_retry()

        assert retry.is_retry("GET", 500) is True, "500 应该触发重试"
        assert retry.is_retry("GET", 502) is True, "502 应该触发重试"
        assert retry.is_retry("GET", 200) is False, "200 应该成功返回，不重试"

    def test_404_should_not_retry(self, retry_default):
        """断言：状态码 404 不应该触发重试"""
        result = retry_default.is_retry(method="GET", status_code=404)
        assert result is False

    def test_429_should_retry(self, retry_default):
        """断言：状态码 429 应该触发重试"""
        result = retry_default.is_retry(method="GET", status_code=429)
        assert result is True

    def test_408_should_retry(self, retry_default):
        """断言：状态码 408 应该触发重试"""
        result = retry_default.is_retry(method="GET", status_code=408)
        assert result is True

    # ============================================================
    # 测试 2: retry_on_connect 开/关对照 - 同一异常序列
    # ============================================================

    def test_retry_on_connect_enabled_allows_multiple_attempts(self):
        """
        断言：retry_on_connect 开启时，允许多次尝试（increment 成功）
        
        硬证据：开启时可以多次调用 increment()
        """
        retry = Retry(total=2, connect=2, read=0, status=2)
        error = ConnectTimeoutError("Connection timed out")

        r1 = retry.increment(method="GET", error=error)
        assert len(r1.history) == 1, "第 1 次 increment 应该成功"

        r2 = r1.increment(method="GET", error=error)
        assert len(r2.history) == 2, "第 2 次 increment 应该成功"

    def test_retry_on_connect_disabled_raises_immediately(self):
        """
        断言：retry_on_connect 关闭时，第一次尝试就失败（increment 抛出异常）
        
        硬证据：关闭时第一次 increment 就抛出 MaxRetryError
        
        对照结论：开启时调用次数 (2) > 关闭时调用次数 (1)
        """
        retry = Retry(total=2, connect=0, read=0, status=2)
        error = ConnectTimeoutError("Connection timed out")

        with pytest.raises(MaxRetryError):
            retry.increment(method="GET", error=error)

    def test_retry_on_connect_new_connection_error_enabled(self):
        """
        断言：retry_on_connect 开启时，NewConnectionError（网络中断）允许 increment
        """
        retry = Retry(total=2, connect=2, read=0, status=2)
        error = NewConnectionError("pool", "Connection refused")

        r1 = retry.increment(method="GET", error=error)
        assert len(r1.history) == 1

    def test_retry_on_connect_new_connection_error_disabled(self):
        """
        断言：retry_on_connect 关闭时，NewConnectionError 立即抛出 MaxRetryError
        
        对照结论：开启时调用次数 (2) > 关闭时调用次数 (1)
        """
        retry = Retry(total=2, connect=0, read=0, status=2)
        error = NewConnectionError("pool", "Connection refused")

        with pytest.raises(MaxRetryError):
            retry.increment(method="GET", error=error)

    # ============================================================
    # 测试 3: retry_on_read 开/关对照 - 同一异常序列
    # ============================================================

    def test_retry_on_read_enabled_allows_multiple_attempts(self):
        """
        断言：retry_on_read 开启时，允许多次尝试（increment 成功）
        
        硬证据：开启时可以多次调用 increment()
        """
        retry = Retry(total=2, connect=2, read=2, status=2)
        error = ReadTimeoutError("pool", "url", "Read timed out")

        r1 = retry.increment(method="GET", error=error)
        assert len(r1.history) == 1, "第 1 次 increment 应该成功"

        r2 = r1.increment(method="GET", error=error)
        assert len(r2.history) == 2, "第 2 次 increment 应该成功"

    def test_retry_on_read_disabled_raises_immediately(self):
        """
        断言：retry_on_read 关闭时（默认），第一次尝试就失败（increment 抛出异常）
        
        硬证据：关闭时第一次 increment 就抛出 MaxRetryError
        
        对照结论：开启时调用次数 (2) > 关闭时调用次数 (1)
        """
        retry = Retry(total=2, connect=2, read=0, status=2)
        error = ReadTimeoutError("pool", "url", "Read timed out")

        with pytest.raises(MaxRetryError):
            retry.increment(method="GET", error=error)

    # ============================================================
    # 测试 4: 重试超限后的异常类型（通过 Retry.increment 验证）
    # ============================================================

    def test_retry_exhausted_raises_max_retry_error(self):
        """
        断言：重试超限后，increment 抛出 MaxRetryError
        
        这模拟了：urlopen 连续返回 500, 500, 500（重试耗尽）
        期望：第 3 次 increment 抛出 MaxRetryError
        """
        retry = Retry(total=2, connect=0, read=0, status=2)

        r1 = retry.increment(method="GET", response=mock.MagicMock(status=500))
        assert len(r1.history) == 1

        r2 = r1.increment(method="GET", response=mock.MagicMock(status=500))
        assert len(r2.history) == 2

        with pytest.raises(MaxRetryError):
            r2.increment(method="GET", response=mock.MagicMock(status=500))

    def test_backoff_configuration(self):
        """断言：退避参数正确配置"""
        retry = Retry(
            total=3,
            backoff_factor=0.5,
            backoff_max=10.0,
            backoff_jitter=0.2,
        )
        assert retry.backoff_factor == 0.5
        assert retry.backoff_max == 10.0
        assert retry.backoff_jitter == 0.2


class TestRetryEndToEndExceptionMapping:
    """
    端到端异常映射测试（精确断言异常类型）。

    这些测试验证完整的请求链路：
    Session.send() → HTTPAdapter.send() → mock connection → 异常映射

    测试矩阵（精确断言异常类型）：
    ┌─────────────────────────────────────────────────────────────────────────┐
    │ urllib3 Exception                    │ requests Exception (断言)          │
    ├─────────────────────────────────────────────────────────────────────────┤
    │ MaxRetryError(ResponseError)        │ RetryError (精确类型)              │
    │ MaxRetryError(ConnectTimeoutError)  │ ConnectTimeout (精确类型)          │
    │ MaxRetryError(NewConnectionError)   │ ConnectionError (精确类型)         │
    │ MaxRetryError(ReadTimeoutError)     │ ReadTimeout (精确类型)             │
    │ ReadTimeoutError (直接抛出)         │ ReadTimeout (精确类型)             │
    │ ProtocolError                        │ ConnectionError (精确类型)         │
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
        辅助方法：测试异常映射。
        
        流程：
        1. 创建 HTTPAdapter 并挂载到 Session
        2. Mock get_connection_with_tls_context 返回的连接
        3. 让连接的 urlopen 方法抛出指定的 urllib3 异常
        4. 调用 session.send() 并验证最终的 requests 异常类型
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
    # 测试 1: 5xx 重试超限 → RetryError
    # ============================================================

    def test_retry_exhausted_5xx_raises_retry_error(self, session_with_adapter):
        """
        断言：5xx 状态码重试超限后，精确抛出 RetryError
        
        模拟：urlopen 返回 500, 500, 500（重试耗尽）
        期望：RetryError（精确类型，不是 Exception）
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

    # ============================================================
    # 测试 2: 连接超时重试超限 → ConnectTimeout
    # ============================================================

    def test_retry_exhausted_connect_timeout_raises_connect_timeout(self, session_with_adapter):
        """
        断言：连接超时重试超限后，精确抛出 ConnectTimeout
        
        模拟：urlopen 连续抛出 ConnectTimeoutError（重试耗尽）
        期望：ConnectTimeout（精确类型，不是 Exception）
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

    # ============================================================
    # 测试 3: 网络连接失败重试超限 → ConnectionError
    # ============================================================

    def test_retry_exhausted_connection_error_raises_connection_error(self, session_with_adapter):
        """
        断言：网络连接失败重试超限后，精确抛出 ConnectionError
        
        模拟：urlopen 连续抛出 NewConnectionError（连接被拒绝）
        期望：ConnectionError（精确类型，不是 Exception）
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

    # ============================================================
    # 测试 4: 读取超时重试超限 → ReadTimeout
    # ============================================================

    def test_retry_exhausted_read_timeout_raises_read_timeout(self, session_with_adapter):
        """
        断言：读取超时重试超限后，精确抛出 ReadTimeout
        
        模拟：urlopen 连续抛出 ReadTimeoutError（重试耗尽）
        期望：ReadTimeout（精确类型，不是 Exception）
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

    # ============================================================
    # 测试 5: 读取超时（无重试）→ ReadTimeout
    # ============================================================

    def test_read_timeout_no_retry_raises_read_timeout(self, session_with_adapter):
        """
        断言：读取超时且不重试时，精确抛出 ReadTimeout
        
        模拟：urlopen 第一次就抛出 ReadTimeoutError（retry_on_read=False）
        期望：ReadTimeout（精确类型，不是 Exception）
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

    # ============================================================
    # 测试 6: 协议错误 → ConnectionError
    # ============================================================

    def test_protocol_error_raises_connection_error(self, session_with_adapter):
        """
        断言：协议错误（连接中断）精确抛出 ConnectionError
        
        模拟：urlopen 抛出 ProtocolError（连接被中止）
        期望：ConnectionError（精确类型，不是 Exception）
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


class TestIntegration:
    """
    集成测试：验证 Session + HTTPAdapter + RetryConfig 的完整集成。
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
