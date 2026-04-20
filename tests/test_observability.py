"""
Tests for the observability features in Requests.

These tests verify:
1. Backward compatibility - existing API still works
2. New observability features work correctly
3. Event hooks are triggered properly
4. Metrics are collected correctly
"""

import pytest
from unittest.mock import Mock, patch, MagicMock
from datetime import timedelta
import json

import requests
from requests import (
    Session, Request, PreparedRequest, Response,
    RequestMetrics, RequestContext, generate_request_id
)
from requests.hooks import HOOKS, default_hooks, dispatch_hook
from requests.models import Response


class TestBackwardCompatibility:
    """Test that existing API still works."""
    
    def test_basic_get_still_works(self, httpbin):
        """Test that a simple GET request still works."""
        response = requests.get(httpbin.url + "/get")
        assert response.status_code == 200
        assert isinstance(response.json(), dict)
    
    def test_session_still_works(self, httpbin):
        """Test that Session usage still works."""
        with Session() as session:
            response = session.get(httpbin.url + "/get")
            assert response.status_code == 200
    
    def test_response_attributes_unchanged(self, httpbin):
        """Test that Response attributes are unchanged."""
        response = requests.get(httpbin.url + "/get")
        assert hasattr(response, 'status_code')
        assert hasattr(response, 'headers')
        assert hasattr(response, 'url')
        assert hasattr(response, 'history')
        assert hasattr(response, 'elapsed')
        assert hasattr(response, 'request')
        assert hasattr(response, 'cookies')
    
    def test_existing_hooks_still_work(self, httpbin):
        """Test that existing 'response' hook still works."""
        hook_called = []
        
        def response_hook(response, **kwargs):
            hook_called.append(True)
            return response
        
        with Session() as session:
            session.hooks['response'].append(response_hook)
            response = session.get(httpbin.url + "/get")
            assert len(hook_called) == 1
            assert response.status_code == 200
    
    def test_prepare_request_still_works(self):
        """Test that prepare_request still works."""
        with Session() as session:
            req = Request('GET', 'https://example.com/test')
            prepared = session.prepare_request(req)
            assert isinstance(prepared, PreparedRequest)
            assert prepared.method == 'GET'
            assert prepared.url == 'https://example.com/test'
    
    def test_send_with_prepared_still_works(self, httpbin):
        """Test that send with PreparedRequest still works."""
        with Session() as session:
            req = Request('GET', httpbin.url + "/get")
            prepared = session.prepare_request(req)
            response = session.send(prepared)
            assert response.status_code == 200


class TestRequestMetrics:
    """Test the RequestMetrics class."""
    
    def test_generate_request_id(self):
        """Test that request IDs are generated correctly."""
        req_id1 = generate_request_id()
        req_id2 = generate_request_id()
        
        assert isinstance(req_id1, str)
        assert len(req_id1) == 36  # UUID4 format
        assert req_id1 != req_id2  # Should be unique
    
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
        assert metrics.retry_count == 0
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
        assert metrics.retry_count == 0
        
        metrics.increment_redirect()
        assert metrics.redirect_count == 1
        
        metrics.increment_redirect()
        assert metrics.redirect_count == 2
        
        metrics.increment_retry()
        assert metrics.retry_count == 1
    
    def test_request_metrics_is_success(self):
        """Test is_success property."""
        # Success cases
        metrics = RequestMetrics()
        metrics.end(status=200)
        assert metrics.is_success is True
        
        metrics2 = RequestMetrics()
        metrics2.end(status=301)
        assert metrics2.is_success is True
        
        # Failure cases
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
        assert metrics6.is_success is False  # No status set
    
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
        
        d = metrics.to_dict()
        
        assert isinstance(d, dict)
        assert d['request_id'] == metrics.request_id
        assert d['method'] == 'GET'
        assert d['url'] == 'https://example.com/start'
        assert d['final_url'] == 'https://example.com/end'
        assert d['redirect_count'] == 1
        assert d['retry_count'] == 0
        assert d['final_status'] == 200
        assert d['is_success'] is True
        assert 'elapsed_seconds' in d
        assert 'start_time' in d
        assert 'end_time' in d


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
            'retry',
            'error',
        ]
        
        for hook in expected_hooks:
            assert hook in HOOKS
    
    def test_default_hooks_includes_all_events(self):
        """Test that default_hooks creates empty lists for all events."""
        hooks = default_hooks()
        
        for hook_name in HOOKS:
            assert hook_name in hooks
            assert hooks[hook_name] == []
    
    def test_dispatch_hook_swallows_exceptions(self):
        """Test that dispatch_hook swallows exceptions from hooks."""
        
        def bad_hook(data, **kwargs):
            raise ValueError("This hook is broken")
        
        # Should not raise
        result = dispatch_hook('test', {'test': [bad_hook]}, 'data')
        assert result == 'data'  # Should return original data
    
    def test_request_start_hook_triggered(self, httpbin):
        """Test that request_start hook is triggered."""
        hook_data = []
        
        def on_request_start(request, **kwargs):
            hook_data.append({
                'request': request,
                'metrics': kwargs.get('metrics'),
            })
            return request
        
        with Session() as session:
            session.hooks['request_start'].append(on_request_start)
            response = session.get(httpbin.url + "/get")
            
            assert len(hook_data) == 1
            assert hook_data[0]['request'] is not None
            assert isinstance(hook_data[0]['request'], PreparedRequest)
            assert hook_data[0]['metrics'] is not None
            assert isinstance(hook_data[0]['metrics'], RequestMetrics)
    
    def test_request_end_hook_triggered_on_success(self, httpbin):
        """Test that request_end hook is triggered on success."""
        hook_data = []
        
        def on_request_end(data, **kwargs):
            hook_data.append(data)
            return data
        
        with Session() as session:
            session.hooks['request_end'].append(on_request_end)
            response = session.get(httpbin.url + "/get")
            
            assert len(hook_data) == 1
            assert 'response' in hook_data[0]
            assert hook_data[0]['response'] is response
            assert 'metrics' in hook_data[0]
            assert hook_data[0]['exception'] is None
    
    def test_error_hook_triggered(self):
        """Test that error hook is triggered on exception."""
        hook_data = []
        
        def on_error(exception, **kwargs):
            hook_data.append(exception)
            return exception
        
        def on_request_end(data, **kwargs):
            hook_data.append(('request_end', data))
            return data
        
        with Session() as session:
            session.hooks['error'].append(on_error)
            session.hooks['request_end'].append(on_request_end)
            
            with patch.object(session, 'get_adapter') as mock_get_adapter:
                mock_adapter = Mock()
                mock_adapter.send.side_effect = ValueError("Connection failed")
                mock_get_adapter.return_value = mock_adapter
                
                with pytest.raises(ValueError):
                    session.get("http://example.com/test")
            
            # Both error and request_end should be triggered
            assert len(hook_data) >= 1
            # Check that error hook was called with the exception
            error_calls = [h for h in hook_data if isinstance(h, ValueError)]
            assert len(error_calls) >= 1
            
            # Check that request_end was called with exception data
            request_end_calls = [h for h in hook_data if isinstance(h, tuple) and h[0] == 'request_end']
            assert len(request_end_calls) >= 1
            assert request_end_calls[0][1]['exception'] is not None
            assert request_end_calls[0][1]['response'] is None


class TestResponseObservabilityAttributes:
    """Test the new observability attributes on Response."""
    
    def test_response_has_new_attributes(self, httpbin):
        """Test that Response has all new observability attributes."""
        response = requests.get(httpbin.url + "/get")
        
        # Check new properties
        assert hasattr(response, 'request_id')
        assert hasattr(response, 'redirect_count')
        assert hasattr(response, 'retry_count')
        assert hasattr(response, 'is_success')
        assert hasattr(response, 'metrics')
        assert hasattr(response, 'get_metrics_dict')
    
    def test_response_request_id(self, httpbin):
        """Test that request_id is available on Response."""
        response = requests.get(httpbin.url + "/get")
        
        assert response.request_id is not None
        assert isinstance(response.request_id, str)
        assert len(response.request_id) == 36  # UUID4 format
    
    def test_response_redirect_count(self, httpbin):
        """Test redirect_count on Response."""
        # Simple request with no redirects
        response = requests.get(httpbin.url + "/get")
        assert response.redirect_count == 0
        
        # Response created directly (no metrics) should fallback to history length
        direct_response = Response()
        direct_response.history = ['fake', 'history', 'items']
        assert direct_response.redirect_count == 3
    
    def test_response_retry_count(self, httpbin):
        """Test retry_count on Response."""
        response = requests.get(httpbin.url + "/get")
        assert response.retry_count == 0
        
        # Direct response should return 0
        direct_response = Response()
        assert direct_response.retry_count == 0
    
    def test_response_is_success(self, httpbin):
        """Test is_success on Response."""
        # 200 is success
        response = requests.get(httpbin.url + "/status/200")
        assert response.is_success is True
        
        # 300-level is success
        # Note: we can't easily test 3xx because requests follows redirects
        # But we can test the property directly
        direct_response = Response()
        direct_response.status_code = 301
        assert direct_response.is_success is True
        
        # 400-level is not success
        direct_response2 = Response()
        direct_response2.status_code = 404
        assert direct_response2.is_success is False
        
        # 500-level is not success
        direct_response3 = Response()
        direct_response3.status_code = 500
        assert direct_response3.is_success is False
    
    def test_response_metrics_property(self, httpbin):
        """Test that metrics property returns the metrics object."""
        response = requests.get(httpbin.url + "/get")
        
        assert response.metrics is not None
        assert isinstance(response.metrics, RequestMetrics)
        assert response.metrics.request_id == response.request_id
    
    def test_response_get_metrics_dict(self, httpbin):
        """Test get_metrics_dict method."""
        response = requests.get(httpbin.url + "/get")
        
        metrics_dict = response.get_metrics_dict()
        
        assert isinstance(metrics_dict, dict)
        assert metrics_dict['request_id'] == response.request_id
        assert metrics_dict['method'] == 'GET'
        assert metrics_dict['final_status'] == 200
        assert metrics_dict['is_success'] is True
        assert 'elapsed_seconds' in metrics_dict
    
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


class TestCustomMetrics:
    """Test passing custom metrics to send()."""
    
    def test_send_with_custom_metrics(self, httpbin):
        """Test that custom metrics can be passed to send()."""
        custom_id = "my-custom-trace-id-12345"
        
        with Session() as session:
            # Create custom metrics
            custom_metrics = RequestMetrics(
                request_id=custom_id,
                method="GET",
                url="https://custom.url/original",
            )
            
            # Prepare request
            req = Request('GET', httpbin.url + "/get")
            prepared = session.prepare_request(req)
            
            # Send with custom metrics
            response = session.send(prepared, metrics=custom_metrics)
            
            # Verify custom metrics were used
            assert response.request_id == custom_id
            assert response.metrics is custom_metrics
            assert response.metrics.final_status == 200


class TestIntegration:
    """Integration tests for observability features."""
    
    def test_full_observability_flow(self, httpbin):
        """Test the full observability flow."""
        events = []
        
        def on_start(request, **kwargs):
            events.append(('start', request.method, request.url, kwargs.get('metrics')))
            return request
        
        def on_end(data, **kwargs):
            events.append(('end', data.get('response'), data.get('metrics')))
            return data
        
        with Session() as session:
            session.hooks['request_start'].append(on_start)
            session.hooks['request_end'].append(on_end)
            
            response = session.get(httpbin.url + "/get")
            
            # Verify events were captured
            assert len(events) == 2
            
            # Start event
            assert events[0][0] == 'start'
            assert events[0][1] == 'GET'
            assert events[0][3] is not None
            
            # End event
            assert events[1][0] == 'end'
            assert events[1][1] is response
            assert events[1][2] is not None
            
            # Verify response metrics
            assert response.request_id is not None
            assert response.redirect_count == 0
            assert response.retry_count == 0
            assert response.is_success is True
            
            # Verify metrics dict
            metrics_dict = response.get_metrics_dict()
            assert metrics_dict['request_id'] == response.request_id
            assert metrics_dict['final_status'] == 200
            assert metrics_dict['is_success'] is True
    
    def test_structured_logging_scenario(self, httpbin):
        """Test a realistic structured logging scenario."""
        log_entries = []
        
        def logging_hook(data, **kwargs):
            response = data.get('response')
            exception = data.get('exception')
            metrics = data.get('metrics')
            
            log_entry = {
                'request_id': metrics.request_id if metrics else None,
                'method': metrics.method if metrics else None,
                'url': metrics.url if metrics else None,
                'final_url': metrics.final_url if metrics else None,
            }
            
            if response:
                log_entry.update({
                    'status': 'success',
                    'status_code': response.status_code,
                    'elapsed_seconds': metrics.elapsed.total_seconds() if metrics else None,
                    'redirect_count': metrics.redirect_count if metrics else 0,
                })
            else:
                log_entry.update({
                    'status': 'error',
                    'error_type': type(exception).__name__ if exception else None,
                })
            
            log_entries.append(log_entry)
            return data
        
        with Session() as session:
            session.hooks['request_end'].append(logging_hook)
            
            # Successful request
            response = session.get(httpbin.url + "/get")
            
            assert len(log_entries) == 1
            assert log_entries[0]['status'] == 'success'
            assert log_entries[0]['status_code'] == 200
            assert log_entries[0]['request_id'] == response.request_id
            assert log_entries[0]['redirect_count'] == 0
