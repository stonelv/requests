"""
Tests for the observability features in Requests.

These tests verify:
1. Backward compatibility - existing API still works
2. New observability features work correctly
3. Event hooks are triggered properly
4. Metrics are collected correctly

Note: These tests use mocking only, no external network dependencies.
"""

import pytest
import warnings
from unittest.mock import Mock, patch, MagicMock
from datetime import timedelta
import datetime
import json
import logging

from requests import (
    Session, Request, PreparedRequest, Response,
    RequestMetrics, RequestContext, generate_request_id
)
from requests.hooks import (
    HOOKS, OBSERVABILITY_HOOKS, default_hooks, dispatch_hook,
    ObservabilityHookWarning
)
from requests.sessions import merge_hooks, merge_setting
from requests.models import Response as ResponseModel


class TestBackwardCompatibility:
    """Test that existing API still works."""
    
    def test_prepare_request_still_works(self):
        """Test that prepare_request still works."""
        with Session() as session:
            req = Request('GET', 'https://example.com/test')
            prepared = session.prepare_request(req)
            assert isinstance(prepared, PreparedRequest)
            assert prepared.method == 'GET'
            assert prepared.url == 'https://example.com/test'
    
    def test_default_hooks_original_behavior(self):
        """Test that default_hooks still includes 'response' and new hooks."""
        hooks = default_hooks()
        assert 'response' in hooks
        for hook_name in HOOKS:
            assert hook_name in hooks
            assert hooks[hook_name] == []


class TestMergeHooksRegression:
    """Regression tests for merge_hooks function.
    
    These tests verify the original merge_hooks behavior is preserved:
    - Only 'response' hook determines whether to merge or return directly
    - New hooks (request_start, request_end, etc.) follow the same logic
    """
    
    def test_session_hooks_non_empty_with_request_response_empty(self):
        """1) session.hooks 非空 + request.hooks={'response':[]}
        
        When session has a non-empty response hook but request has response=[],
        merge_hooks should return session_hooks (not request_hooks).
        """
        def session_resp_hook(r, **kwargs):
            return r
        
        session_hooks = {'response': [session_resp_hook], 'request_start': []}
        request_hooks = {'response': [], 'request_start': []}
        
        result = merge_hooks(request_hooks, session_hooks)
        
        assert result is session_hooks
        assert result['response'] == [session_resp_hook]
    
    def test_request_hooks_is_default_hooks_all_empty(self):
        """2) request.hooks 为 default_hooks() 全空
        
        When request_hooks is default_hooks() (all empty, including response=[]),
        and session_hooks has a non-empty response hook,
        merge_hooks should return session_hooks.
        """
        def session_resp_hook(r, **kwargs):
            return r
        
        session_hooks = {'response': [session_resp_hook]}
        request_hooks = default_hooks()
        
        result = merge_hooks(request_hooks, session_hooks)
        
        assert result is session_hooks
        assert result['response'] == [session_resp_hook]
    
    def test_only_request_start_has_hook_response_empty(self):
        """3) 仅 request_start 有 hook（response 为空）
        
        Original behavior: merge_hooks only checks 'response' hook.
        If session.hooks has response=[] but request_start=[hook],
        and request.hooks has response=[],
        merge_hooks will return request_hooks (losing request_start hook).
        
        This is the original behavior - new hooks are only preserved
        when 'response' hook is also non-empty, or when both have
        non-empty 'response' hooks (which triggers merge_setting).
        """
        def session_start_hook(r, **kwargs):
            return r
        
        session_hooks = {
            'response': [],
            'request_start': [session_start_hook],
        }
        request_hooks = {
            'response': [],
            'request_start': [],
        }
        
        result = merge_hooks(request_hooks, session_hooks)
        
        assert result is request_hooks
    
    def test_both_have_response_hook_merge_order(self):
        """4) session 与 request 同一事件均有 hook 时的合并顺序与保留性
        
        When both session and request have non-empty 'response' hooks,
        merge_setting is used, which:
        1. Creates a dict from session_hooks
        2. Updates with request_hooks (request_hooks override session_hooks)
        
        But for list values, request_hooks.update(...) replaces the list entirely.
        """
        def session_resp_hook(r, **kwargs):
            r._session_called = True
            return r
        
        def request_resp_hook(r, **kwargs):
            r._request_called = True
            return r
        
        session_hooks = {
            'response': [session_resp_hook],
            'request_start': ['session_start'],
        }
        request_hooks = {
            'response': [request_resp_hook],
            'request_end': ['request_end'],
        }
        
        result = merge_hooks(request_hooks, session_hooks)
        
        assert result['response'] == [request_resp_hook]
        assert 'request_start' in result
        assert 'request_end' in result
    
    def test_session_response_empty_request_response_non_empty(self):
        """When session has response=[] but request has non-empty response,
        merge_hooks returns request_hooks.
        """
        def request_resp_hook(r, **kwargs):
            return r
        
        session_hooks = {'response': []}
        request_hooks = {'response': [request_resp_hook]}
        
        result = merge_hooks(request_hooks, session_hooks)
        
        assert result is request_hooks
        assert result['response'] == [request_resp_hook]
    
    def test_both_response_empty_returns_request(self):
        """When both have response=[], merge_hooks returns request_hooks
        (because session_hooks.get("response") == [] is checked first).
        """
        session_hooks = {'response': [], 'request_start': ['session']}
        request_hooks = {'response': [], 'request_start': ['request']}
        
        result = merge_hooks(request_hooks, session_hooks)
        
        assert result is request_hooks
    
    def test_session_hooks_none_returns_request(self):
        """When session_hooks is None, returns request_hooks."""
        request_hooks = {'response': ['hook']}
        
        result = merge_hooks(request_hooks, None)
        
        assert result is request_hooks
    
    def test_request_hooks_none_returns_session(self):
        """When request_hooks is None, and session_hooks has response=[],
        returns request_hooks (None).
        """
        session_hooks = {'response': []}
        
        result = merge_hooks(None, session_hooks)
        
        assert result is None
    
    def test_merge_setting_behavior(self):
        """Verify merge_setting behavior: request overrides session."""
        session_dict = {'a': [1], 'b': [2]}
        request_dict = {'a': [3], 'c': [4]}
        
        result = merge_setting(request_dict, session_dict)
        
        assert result['a'] == [3]
        assert result['b'] == [2]
        assert result['c'] == [4]


class TestRequestMetrics:
    """Test the RequestMetrics class."""
    
    def test_generate_request_id(self):
        """Test that request IDs are generated correctly."""
        req_id1 = generate_request_id()
        req_id2 = generate_request_id()
        
        assert isinstance(req_id1, str)
        assert len(req_id1) == 36
        assert req_id1 != req_id2
    
    def test_request_metrics_defaults(self):
        """Test default values of RequestMetrics."""
        metrics = RequestMetrics()
        
        assert isinstance(metrics.request_id, str)
        assert metrics.method is None
        assert metrics.url is None
        assert metrics.final_url is None
        assert metrics.start_time is None
        assert metrics.end_time is None
        assert metrics.redirect_count == 0
        assert metrics.retry_exhausted_count == 0
        assert metrics.final_status is None
        assert metrics.exception is None
        assert isinstance(metrics.extra, dict)
    
    def test_request_metrics_custom_values(self):
        """Test custom values in RequestMetrics."""
        custom_id = "custom-request-id-123"
        metrics = RequestMetrics(
            request_id=custom_id,
            method="POST",
            url="https://example.com/api",
        )
        
        assert metrics.request_id == custom_id
        assert metrics.method == "POST"
        assert metrics.url == "https://example.com/api"
    
    def test_request_metrics_start_end(self):
        """Test start and end timing."""
        metrics = RequestMetrics()
        
        assert metrics.start_time is None
        assert metrics.end_time is None
        
        metrics.start()
        assert metrics.start_time is not None
        assert metrics.elapsed.total_seconds() >= 0
        
        metrics.end(status=200)
        assert metrics.end_time is not None
        assert metrics.final_status == 200
    
    def test_request_metrics_with_exception(self):
        """Test metrics with exception."""
        metrics = RequestMetrics()
        test_exception = ValueError("Test error")
        
        metrics.start()
        metrics.end(exception=test_exception)
        
        assert metrics.exception is test_exception
        assert metrics.final_status is None
    
    def test_request_metrics_increment_counters(self):
        """Test incrementing redirect and retry counters."""
        metrics = RequestMetrics()
        
        assert metrics.redirect_count == 0
        assert metrics.retry_exhausted_count == 0
        
        metrics.increment_redirect()
        assert metrics.redirect_count == 1
        
        metrics.increment_redirect()
        assert metrics.redirect_count == 2
        
        metrics.retry_exhausted_count = 3
        assert metrics.retry_exhausted_count == 3
    
    def test_request_metrics_is_success(self):
        """Test is_success property."""
        metrics = RequestMetrics()
        metrics.end(status=200)
        assert metrics.is_success is True
        
        metrics2 = RequestMetrics()
        metrics2.end(status=301)
        assert metrics2.is_success is True
        
        metrics3 = RequestMetrics()
        metrics3.end(status=404)
        assert metrics3.is_success is False
        
        metrics4 = RequestMetrics()
        metrics4.end(status=500)
        assert metrics4.is_success is False
        
        metrics5 = RequestMetrics()
        metrics5.end(exception=ValueError("test"))
        assert metrics5.is_success is False
        
        metrics6 = RequestMetrics()
        assert metrics6.is_success is False
    
    def test_request_metrics_to_dict(self):
        """Test to_dict method."""
        metrics = RequestMetrics(
            method="GET",
            url="https://example.com/start",
        )
        metrics.final_url = "https://example.com/end"
        metrics.start()
        metrics.end(status=200)
        metrics.increment_redirect()
        metrics.retry_exhausted_count = 2
        
        d = metrics.to_dict()
        
        assert isinstance(d, dict)
        assert d['request_id'] == metrics.request_id
        assert d['method'] == 'GET'
        assert d['url'] == 'https://example.com/start'
        assert d['final_url'] == 'https://example.com/end'
        assert d['redirect_count'] == 1
        assert d['retry_exhausted_count'] == 2
        assert d['final_status'] == 200
        assert d['is_success'] is True
        assert 'elapsed_seconds' in d
        assert 'start_time' in d
        assert 'end_time' in d
    
    def test_request_metrics_repr(self):
        """Test __repr__ method."""
        metrics = RequestMetrics()
        metrics.end(status=200)
        repr_str = repr(metrics)
        
        assert 'RequestMetrics' in repr_str
        assert 'id=' in repr_str
        assert 'retries_exhausted' in repr_str


class TestRequestContext:
    """Test the RequestContext context manager."""
    
    def test_request_context_basic(self):
        """Test basic usage of RequestContext."""
        with RequestContext(method="GET", url="https://example.com") as ctx:
            assert ctx.metrics.start_time is not None
            assert ctx.metrics.method == "GET"
            assert ctx.metrics.url == "https://example.com"
        
        assert ctx.metrics.end_time is not None
    
    def test_request_context_custom_id(self):
        """Test RequestContext with custom request ID."""
        custom_id = "my-custom-id"
        with RequestContext(request_id=custom_id) as ctx:
            assert ctx.metrics.request_id == custom_id
    
    def test_request_context_with_exception(self):
        """Test that exceptions are captured in context."""
        test_exception = ValueError("Test error")
        
        try:
            with RequestContext(method="GET", url="https://example.com") as ctx:
                raise test_exception
        except ValueError:
            pass
        
        assert ctx.metrics.exception is test_exception


class TestNewHooks:
    """Test the new event hooks."""
    
    def test_hooks_list_includes_new_events(self):
        """Test that HOOKS includes all new events."""
        expected_hooks = [
            'response',
            'request_start',
            'request_end',
            'redirect',
            'retries_exhausted',
            'error',
        ]
        
        for hook in expected_hooks:
            assert hook in HOOKS
    
    def test_observability_hooks_constant(self):
        """Test that OBSERVABILITY_HOOKS contains only new hooks."""
        assert 'response' not in OBSERVABILITY_HOOKS
        
        for hook_name in ['request_start', 'request_end', 'redirect', 'retries_exhausted', 'error']:
            assert hook_name in OBSERVABILITY_HOOKS
    
    def test_response_hook_exceptions_propagate(self):
        """Test that response hook exceptions propagate (backward compatibility)."""
        
        def bad_response_hook(response, **kwargs):
            raise ValueError("Response hook error")
        
        with pytest.raises(ValueError, match="Response hook error"):
            dispatch_hook('response', {'response': [bad_response_hook]}, 'data')
    
    def test_observability_hook_exceptions_are_isolated(self):
        """Test that observability hook exceptions are isolated (don't propagate)."""
        
        def bad_observability_hook(data, **kwargs):
            raise ValueError("Observability hook error")
        
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            
            result = dispatch_hook('request_start', {'request_start': [bad_observability_hook]}, 'data')
            
            assert result == 'data'
            
            assert len(w) >= 1
            assert issubclass(w[-1].category, ObservabilityHookWarning)
            assert "Observability hook" in str(w[-1].message)
    
    def test_observability_hook_exceptions_logged(self, caplog):
        """Test that observability hook exceptions are logged."""
        
        def bad_observability_hook(data, **kwargs):
            raise ValueError("Observability hook error")
        
        with caplog.at_level(logging.WARNING):
            dispatch_hook('request_end', {'request_end': [bad_observability_hook]}, 'data')
            
            warning_records = [r for r in caplog.records if r.levelno == logging.WARNING]
            assert len(warning_records) >= 1
            assert "Observability hook" in warning_records[0].message
    
    def test_observability_hook_warning_subclass(self):
        """Test that ObservabilityHookWarning is a subclass of RequestsWarning."""
        from requests.exceptions import RequestsWarning
        
        assert issubclass(ObservabilityHookWarning, RequestsWarning)
        assert issubclass(ObservabilityHookWarning, Warning)
        
        warning = ObservabilityHookWarning("Test warning")
        assert str(warning) == "Test warning"
    
    def test_response_hook_can_modify_data(self):
        """Test that response hook can modify data (original behavior)."""
        
        def modify_hook(data, **kwargs):
            return data + "_modified"
        
        result = dispatch_hook('response', {'response': [modify_hook]}, 'original')
        assert result == 'original_modified'
    
    def test_observability_hook_can_modify_data(self):
        """Test that observability hook can also modify data."""
        
        def modify_hook(data, **kwargs):
            return data + "_modified"
        
        result = dispatch_hook('request_start', {'request_start': [modify_hook]}, 'original')
        assert result == 'original_modified'
    
    def test_none_return_does_not_modify(self):
        """Test that returning None from hook does not modify data."""
        
        def none_hook(data, **kwargs):
            return None
        
        result = dispatch_hook('response', {'response': [none_hook]}, 'original')
        assert result == 'original'


class TestResponseObservabilityAttributes:
    """Test the new observability attributes on Response."""
    
    def test_response_has_new_attributes(self):
        """Test that Response has all new observability attributes."""
        response = Response()
        
        assert hasattr(response, 'request_id')
        assert hasattr(response, 'redirect_count')
        assert hasattr(response, 'retry_exhausted_count')
        assert hasattr(response, 'is_success')
        assert hasattr(response, 'metrics')
        assert hasattr(response, 'get_metrics_dict')
    
    def test_response_request_id_none_when_no_metrics(self):
        """Test that request_id is None when no metrics are available."""
        response = Response()
        assert response.request_id is None
    
    def test_response_request_id_with_metrics(self):
        """Test that request_id returns metrics.request_id when available."""
        response = Response()
        metrics = RequestMetrics()
        response._metrics = metrics
        
        assert response.request_id == metrics.request_id
    
    def test_response_redirect_count_fallback(self):
        """Test redirect_count falls back to history length when no metrics."""
        response = Response()
        response.history = ['redirect1', 'redirect2', 'redirect3']
        assert response.redirect_count == 3
    
    def test_response_redirect_count_with_metrics(self):
        """Test redirect_count uses metrics.redirect_count when available."""
        response = Response()
        metrics = RequestMetrics()
        metrics.increment_redirect()
        metrics.increment_redirect()
        response._metrics = metrics
        response.history = ['should', 'not', 'be', 'used']
        
        assert response.redirect_count == 2
    
    def test_response_retry_exhausted_count_default(self):
        """Test retry_exhausted_count returns 0 when no metrics."""
        response = Response()
        assert response.retry_exhausted_count == 0
    
    def test_response_retry_exhausted_count_with_metrics(self):
        """Test retry_exhausted_count uses metrics.retry_exhausted_count when available."""
        response = Response()
        metrics = RequestMetrics()
        metrics.retry_exhausted_count = 3
        response._metrics = metrics
        
        assert response.retry_exhausted_count == 3
    
    def test_response_retry_count_backward_compat(self):
        """Test retry_count alias works (backward compatibility)."""
        response = Response()
        response._metrics = RequestMetrics()
        response._metrics.retry_exhausted_count = 5
        
        assert response.retry_count == 5
        assert response.retry_count == response.retry_exhausted_count
    
    def test_response_retry_count_without_metrics(self):
        """Test retry_count returns 0 when no metrics."""
        response = Response()
        assert response.retry_count == 0
    
    def test_response_is_success_without_metrics(self):
        """Test is_success without metrics uses status_code."""
        response = Response()
        response.status_code = 200
        assert response.is_success is True
        
        response.status_code = 301
        assert response.is_success is True
        
        response.status_code = 404
        assert response.is_success is False
        
        response.status_code = 500
        assert response.is_success is False
        
        response.status_code = None
        assert response.is_success is False
    
    def test_response_is_success_with_metrics(self):
        """Test is_success uses metrics.is_success when available."""
        response = Response()
        response.status_code = 404
        
        metrics = RequestMetrics()
        metrics.end(status=200)
        response._metrics = metrics
        
        assert response.is_success is True
    
    def test_response_metrics_property(self):
        """Test metrics property returns _metrics."""
        response = Response()
        assert response.metrics is None
        
        metrics = RequestMetrics()
        response._metrics = metrics
        assert response.metrics is metrics
    
    def test_direct_response_get_metrics_dict(self):
        """Test get_metrics_dict on Response created directly."""
        response = Response()
        response.status_code = 200
        response.url = "https://example.com/test"
        
        metrics_dict = response.get_metrics_dict()
        
        assert isinstance(metrics_dict, dict)
        assert metrics_dict['request_id'] is None
        assert metrics_dict['final_status'] == 200
        assert metrics_dict['final_url'] == "https://example.com/test"
        assert metrics_dict['is_success'] is True
        assert 'retry_exhausted_count' in metrics_dict
    
    def test_response_with_metrics_get_metrics_dict(self):
        """Test get_metrics_dict when metrics is available."""
        response = Response()
        metrics = RequestMetrics(
            method="POST",
            url="https://original.url",
        )
        metrics.final_url = "https://final.url"
        metrics.start()
        metrics.end(status=201)
        metrics.increment_redirect()
        metrics.retry_exhausted_count = 2
        response._metrics = metrics
        
        metrics_dict = response.get_metrics_dict()
        
        assert metrics_dict['request_id'] == metrics.request_id
        assert metrics_dict['method'] == 'POST'
        assert metrics_dict['url'] == 'https://original.url'
        assert metrics_dict['final_url'] == 'https://final.url'
        assert metrics_dict['final_status'] == 201
        assert metrics_dict['redirect_count'] == 1
        assert metrics_dict['retry_exhausted_count'] == 2
        assert metrics_dict['is_success'] is True
    
    def test_get_metrics_dict_legacy_retry_count_key(self):
        """Test that get_metrics_dict includes legacy 'retry_count' key."""
        response = Response()
        metrics = RequestMetrics()
        metrics.retry_exhausted_count = 3
        response._metrics = metrics
        
        metrics_dict = response.get_metrics_dict()
        
        assert 'retry_exhausted_count' in metrics_dict
        assert 'retry_count' in metrics_dict
        assert metrics_dict['retry_exhausted_count'] == 3
        assert metrics_dict['retry_count'] == 3
        assert metrics_dict['retry_count'] == metrics_dict['retry_exhausted_count']
    
    def test_direct_response_get_metrics_dict_legacy_key(self):
        """Test that direct Response get_metrics_dict includes legacy key."""
        response = Response()
        response.status_code = 200
        
        metrics_dict = response.get_metrics_dict()
        
        assert 'retry_exhausted_count' in metrics_dict
        assert 'retry_count' in metrics_dict
        assert metrics_dict['retry_count'] == 0
        assert metrics_dict['retry_count'] == metrics_dict['retry_exhausted_count']


class TestHTTPAdapterSendSignature:
    """Test HTTPAdapter.send signature compatibility with custom adapters."""
    
    def test_httpadapter_send_accepts_original_signature(self):
        """Test that HTTPAdapter.send still works with original signature."""
        from requests.adapters import HTTPAdapter
        
        adapter = HTTPAdapter()
        
        inspect = __import__('inspect')
        sig = inspect.signature(adapter.send)
        params = list(sig.parameters.keys())
        
        assert 'request' in params
        assert 'stream' in params
        assert 'timeout' in params
        assert 'verify' in params
        assert 'cert' in params
        assert 'proxies' in params
        assert 'metrics' not in params
        assert 'hooks' not in params


class TestCustomMetrics:
    """Test passing custom metrics to send()."""
    
    def _create_mock_response(self, status_code=200, url="https://example.com"):
        """Helper to create a mock response."""
        mock_response = Response()
        mock_response.status_code = status_code
        mock_response.url = url
        mock_response.history = []
        mock_response.elapsed = timedelta(seconds=0.5)
        mock_response._content = b'{"ok": true}'
        mock_response._content_consumed = True
        mock_response.raw = Mock()
        mock_response.cookies = Mock()
        return mock_response
    
    def test_send_with_custom_metrics(self):
        """Test that custom metrics can be passed to send()."""
        custom_id = "my-custom-trace-id-12345"
        
        with Session() as session:
            custom_metrics = RequestMetrics(
                request_id=custom_id,
                method="GET",
                url="https://custom.url/original",
            )
            
            req = Request('GET', 'https://example.com/test')
            prepared = session.prepare_request(req)
            
            mock_response = self._create_mock_response(url="https://custom.url/final")
            
            with patch.object(session, 'get_adapter') as mock_get_adapter:
                mock_adapter = Mock()
                mock_adapter.send.return_value = mock_response
                mock_get_adapter.return_value = mock_adapter
                
                response = session.send(prepared, metrics=custom_metrics)
                
                assert response.request_id == custom_id
                assert response.metrics is custom_metrics
                assert response.metrics.final_status == 200
                assert response.metrics.final_url == "https://custom.url/final"


class TestSessionObservability:
    """Test observability integration in Session.
    
    Important note on merge_hooks behavior:
    - merge_hooks only checks the 'response' hook to determine whether to merge
    - To use observability hooks (request_start, request_end, etc.) via session.hooks,
      you must also have a non-empty 'response' hook, or both session and request
      must have non-empty 'response' hooks (which triggers merge_setting)
    - Alternatively, you can pass hooks directly to request()/send() via the hooks=
      parameter, which bypasses merge_hooks for that specific call
    """
    
    def _create_mock_response(self, status_code=200, url="https://example.com"):
        """Helper to create a mock response."""
        mock_response = Response()
        mock_response.status_code = status_code
        mock_response.url = url
        mock_response.history = []
        mock_response.elapsed = timedelta(seconds=0.5)
        mock_response._content = b'{"ok": true}'
        mock_response._content_consumed = True
        mock_response.raw = Mock()
        mock_response.cookies = Mock()
        return mock_response
    
    def _noop_response_hook(self, response, **kwargs):
        """No-op response hook used to trigger merge_setting.
        
        merge_hooks only checks the 'response' hook. If 'response' is empty,
        other hooks may be lost. Adding a no-op 'response' hook ensures
        merge_setting is triggered, preserving all hooks.
        """
        return response
    
    def test_request_start_hook_triggered(self):
        """Test that request_start hook is triggered.
        
        Note: We add a no-op response hook to ensure merge_setting is triggered.
        See class docstring for details.
        """
        hook_data = []
        
        def on_request_start(request, **kwargs):
            hook_data.append({
                'request': request,
                'metrics': kwargs.get('metrics'),
            })
            return request
        
        with Session() as session:
            session.hooks['response'].append(self._noop_response_hook)
            session.hooks['request_start'].append(on_request_start)
            
            req = Request('GET', 'https://example.com/test')
            prepared = session.prepare_request(req)
            
            mock_response = self._create_mock_response()
            
            with patch.object(session, 'get_adapter') as mock_get_adapter:
                mock_adapter = Mock()
                mock_adapter.send.return_value = mock_response
                mock_get_adapter.return_value = mock_adapter
                
                response = session.send(prepared)
                
                assert len(hook_data) == 1
                assert hook_data[0]['request'] is not None
                assert isinstance(hook_data[0]['metrics'], RequestMetrics)
                assert response.request_id == hook_data[0]['metrics'].request_id
    
    def test_request_end_hook_triggered_on_success(self):
        """Test that request_end hook is triggered on success.
        
        Note: We add a no-op response hook to ensure merge_setting is triggered.
        See class docstring for details.
        """
        hook_data = []
        
        def on_request_end(data, **kwargs):
            hook_data.append(data)
            return data
        
        with Session() as session:
            session.hooks['response'].append(self._noop_response_hook)
            session.hooks['request_end'].append(on_request_end)
            
            req = Request('GET', 'https://example.com/test')
            prepared = session.prepare_request(req)
            
            mock_response = self._create_mock_response()
            
            with patch.object(session, 'get_adapter') as mock_get_adapter:
                mock_adapter = Mock()
                mock_adapter.send.return_value = mock_response
                mock_get_adapter.return_value = mock_adapter
                
                response = session.send(prepared)
                
                assert len(hook_data) == 1
                assert 'response' in hook_data[0]
                assert hook_data[0]['response'] is response
                assert 'metrics' in hook_data[0]
                assert hook_data[0]['exception'] is None
    
    def test_error_hook_triggered_on_exception(self):
        """Test that error hook is triggered on exception.
        
        Note: We add a no-op response hook to ensure merge_setting is triggered.
        See class docstring for details.
        """
        hook_data = []
        
        def on_error(exception, **kwargs):
            hook_data.append(('error', exception, kwargs.get('metrics')))
            return exception
        
        def on_request_end(data, **kwargs):
            hook_data.append(('request_end', data))
            return data
        
        with Session() as session:
            session.hooks['response'].append(self._noop_response_hook)
            session.hooks['error'].append(on_error)
            session.hooks['request_end'].append(on_request_end)
            
            req = Request('GET', 'https://example.com/test')
            prepared = session.prepare_request(req)
            
            test_exception = ValueError("Connection failed")
            
            with patch.object(session, 'get_adapter') as mock_get_adapter:
                mock_adapter = Mock()
                mock_adapter.send.side_effect = test_exception
                mock_get_adapter.return_value = mock_adapter
                
                with pytest.raises(ValueError):
                    session.send(prepared)
            
            error_calls = [h for h in hook_data if h[0] == 'error']
            assert len(error_calls) == 1
            assert error_calls[0][1] is test_exception
            assert isinstance(error_calls[0][2], RequestMetrics)
            
            request_end_calls = [h for h in hook_data if h[0] == 'request_end']
            assert len(request_end_calls) == 1
            assert request_end_calls[0][1]['exception'] is test_exception
            assert request_end_calls[0][1]['response'] is None
    
    def test_response_metrics_attached(self):
        """Test that metrics is attached to response."""
        with Session() as session:
            req = Request('GET', 'https://example.com/test')
            prepared = session.prepare_request(req)
            
            mock_response = self._create_mock_response()
            
            with patch.object(session, 'get_adapter') as mock_get_adapter:
                mock_adapter = Mock()
                mock_adapter.send.return_value = mock_response
                mock_get_adapter.return_value = mock_adapter
                
                response = session.send(prepared)
                
                assert response._metrics is not None
                assert isinstance(response._metrics, RequestMetrics)
                assert response.request_id is not None
                assert response.is_success is True
    
    def test_full_observability_flow(self):
        """Test the full observability flow with mocking.
        
        Note: We add a no-op response hook to ensure merge_setting is triggered.
        See class docstring for details.
        """
        events = []
        
        def on_start(request, **kwargs):
            events.append(('start', request.method, request.url, kwargs.get('metrics')))
            return request
        
        def on_end(data, **kwargs):
            events.append(('end', data.get('response'), data.get('metrics')))
            return data
        
        with Session() as session:
            session.hooks['response'].append(self._noop_response_hook)
            session.hooks['request_start'].append(on_start)
            session.hooks['request_end'].append(on_end)
            
            req = Request('GET', 'https://example.com/test')
            prepared = session.prepare_request(req)
            
            mock_response = self._create_mock_response()
            
            with patch.object(session, 'get_adapter') as mock_get_adapter:
                mock_adapter = Mock()
                mock_adapter.send.return_value = mock_response
                mock_get_adapter.return_value = mock_adapter
                
                response = session.send(prepared)
                
                assert len(events) == 2
                
                assert events[0][0] == 'start'
                assert events[0][1] == 'GET'
                assert events[0][2] == 'https://example.com/test'
                assert events[0][3] is not None
                
                assert events[1][0] == 'end'
                assert events[1][1] is response
                assert events[1][2] is not None
                
                assert response.request_id is not None
                assert response.redirect_count == 0
                assert response.retry_exhausted_count == 0
                assert response.is_success is True
                
                metrics_dict = response.get_metrics_dict()
                assert metrics_dict['request_id'] == response.request_id
                assert metrics_dict['final_status'] == 200
                assert metrics_dict['is_success'] is True


class TestHookIsolation:
    """Test that observability hooks are isolated from main request flow."""
    
    def _create_mock_response(self):
        """Helper to create a mock response."""
        mock_response = Response()
        mock_response.status_code = 200
        mock_response.url = "https://example.com"
        mock_response.history = []
        mock_response.elapsed = timedelta(seconds=0.5)
        mock_response._content = b'{"ok": true}'
        mock_response._content_consumed = True
        mock_response.raw = Mock()
        mock_response.cookies = Mock()
        return mock_response
    
    def test_bad_observability_hook_does_not_break_request(self):
        """Test that a failing observability hook doesn't break the request."""
        
        def bad_start_hook(request, **kwargs):
            raise RuntimeError("Hook failed!")
        
        def bad_end_hook(data, **kwargs):
            raise ValueError("End hook failed!")
        
        with Session() as session:
            session.hooks['request_start'].append(bad_start_hook)
            session.hooks['request_end'].append(bad_end_hook)
            
            req = Request('GET', 'https://example.com/test')
            prepared = session.prepare_request(req)
            
            mock_response = self._create_mock_response()
            
            with patch.object(session, 'get_adapter') as mock_get_adapter:
                mock_adapter = Mock()
                mock_adapter.send.return_value = mock_response
                mock_get_adapter.return_value = mock_adapter
                
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", ObservabilityHookWarning)
                    
                    response = session.send(prepared)
                    
                    assert response.status_code == 200
                    assert response.request_id is not None
    
    def test_response_hook_still_propagates_exceptions(self):
        """Test that response hook exceptions still propagate (backward compatibility)."""
        
        def bad_response_hook(response, **kwargs):
            raise ValueError("Response hook error")
        
        with Session() as session:
            session.hooks['response'].append(bad_response_hook)
            
            req = Request('GET', 'https://example.com/test')
            prepared = session.prepare_request(req)
            
            mock_response = self._create_mock_response()
            
            with patch.object(session, 'get_adapter') as mock_get_adapter:
                mock_adapter = Mock()
                mock_adapter.send.return_value = mock_response
                mock_get_adapter.return_value = mock_adapter
                
                with pytest.raises(ValueError, match="Response hook error"):
                    session.send(prepared)
