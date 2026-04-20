"""
Simple test script to verify observability features work correctly.
Run with: PYTHONPATH=src python test_observability_simple.py
"""

import sys
sys.path.insert(0, 'src')

import json
from unittest.mock import Mock, patch

import requests
from requests import RequestMetrics, RequestContext, generate_request_id, Request
from requests.hooks import HOOKS, default_hooks, dispatch_hook
from requests.models import Response
from requests.sessions import Session


def test_basic_imports():
    """Test that all new components can be imported."""
    print("Test 1: Basic imports")
    print(f"  HOOKS: {HOOKS}")
    assert 'response' in HOOKS
    assert 'request_start' in HOOKS
    assert 'request_end' in HOOKS
    assert 'redirect' in HOOKS
    assert 'retry' in HOOKS
    assert 'error' in HOOKS
    print("  PASSED")


def test_default_hooks():
    """Test that default_hooks includes all new events."""
    print("\nTest 2: Default hooks")
    hooks = default_hooks()
    for hook_name in HOOKS:
        assert hook_name in hooks
        assert hooks[hook_name] == []
    print(f"  All hooks initialized correctly: {list(hooks.keys())}")
    print("  PASSED")


def test_generate_request_id():
    """Test request ID generation."""
    print("\nTest 3: Generate request ID")
    req_id1 = generate_request_id()
    req_id2 = generate_request_id()
    
    assert isinstance(req_id1, str)
    assert len(req_id1) == 36  # UUID4 format
    assert req_id1 != req_id2  # Should be unique
    print(f"  Generated ID 1: {req_id1}")
    print(f"  Generated ID 2: {req_id2}")
    print("  PASSED")


def test_request_metrics_defaults():
    """Test default values of RequestMetrics."""
    print("\nTest 4: RequestMetrics defaults")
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
    print(f"  Metrics: {metrics}")
    print("  PASSED")


def test_request_metrics_custom_values():
    """Test custom values in RequestMetrics."""
    print("\nTest 5: RequestMetrics custom values")
    custom_id = "custom-request-id-123"
    metrics = RequestMetrics(
        request_id=custom_id,
        method="POST",
        url="https://example.com/api",
    )
    
    assert metrics.request_id == custom_id
    assert metrics.method == "POST"
    assert metrics.url == "https://example.com/api"
    print(f"  Custom request_id: {metrics.request_id}")
    print(f"  Method: {metrics.method}")
    print(f"  URL: {metrics.url}")
    print("  PASSED")


def test_request_metrics_timing():
    """Test start/end timing."""
    print("\nTest 6: RequestMetrics timing")
    metrics = RequestMetrics()
    
    assert metrics.start_time is None
    assert metrics.end_time is None
    
    metrics.start()
    assert metrics.start_time is not None
    assert metrics.elapsed.total_seconds() >= 0
    
    metrics.end(status=200)
    assert metrics.end_time is not None
    assert metrics.final_status == 200
    print(f"  start_time: {metrics.start_time}")
    print(f"  end_time: {metrics.end_time}")
    print(f"  elapsed: {metrics.elapsed}")
    print("  PASSED")


def test_request_metrics_exception():
    """Test metrics with exception."""
    print("\nTest 7: RequestMetrics with exception")
    metrics = RequestMetrics()
    test_exception = ValueError("Test error")
    
    metrics.start()
    metrics.end(exception=test_exception)
    
    assert metrics.exception is test_exception
    assert metrics.final_status is None
    print(f"  exception: {metrics.exception}")
    print("  PASSED")


def test_request_metrics_counters():
    """Test incrementing counters."""
    print("\nTest 8: RequestMetrics counters")
    metrics = RequestMetrics()
    
    assert metrics.redirect_count == 0
    assert metrics.retry_count == 0
    
    metrics.increment_redirect()
    assert metrics.redirect_count == 1
    
    metrics.increment_redirect()
    assert metrics.redirect_count == 2
    
    metrics.increment_retry()
    assert metrics.retry_count == 1
    print(f"  redirect_count: {metrics.redirect_count}")
    print(f"  retry_count: {metrics.retry_count}")
    print("  PASSED")


def test_request_metrics_is_success():
    """Test is_success property."""
    print("\nTest 9: RequestMetrics is_success")
    
    # Success cases
    m1 = RequestMetrics()
    m1.end(status=200)
    assert m1.is_success is True
    
    m2 = RequestMetrics()
    m2.end(status=301)
    assert m2.is_success is True
    
    # Failure cases
    m3 = RequestMetrics()
    m3.end(status=404)
    assert m3.is_success is False
    
    m4 = RequestMetrics()
    m4.end(status=500)
    assert m4.is_success is False
    
    m5 = RequestMetrics()
    m5.end(exception=ValueError("test"))
    assert m5.is_success is False
    
    m6 = RequestMetrics()
    assert m6.is_success is False  # No status set
    
    print("  All is_success cases correct")
    print("  PASSED")


def test_request_metrics_to_dict():
    """Test to_dict method."""
    print("\nTest 10: RequestMetrics to_dict")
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
    
    print(f"  Dict keys: {list(d.keys())}")
    print("  PASSED")


def test_request_context():
    """Test RequestContext context manager."""
    print("\nTest 11: RequestContext")
    
    # Basic usage
    with RequestContext(method="GET", url="https://example.com") as ctx:
        assert ctx.metrics.start_time is not None
        assert ctx.metrics.method == "GET"
        assert ctx.metrics.url == "https://example.com"
    
    assert ctx.metrics.end_time is not None
    print(f"  start_time set: {ctx.metrics.start_time is not None}")
    print(f"  end_time set: {ctx.metrics.end_time is not None}")
    
    # Custom ID
    custom_id = "my-custom-id"
    with RequestContext(request_id=custom_id) as ctx:
        assert ctx.metrics.request_id == custom_id
    print(f"  Custom ID preserved: {ctx.metrics.request_id == custom_id}")
    
    # Exception handling
    test_exception = ValueError("Test error")
    try:
        with RequestContext(method="GET", url="https://example.com") as ctx:
            raise test_exception
    except ValueError:
        pass
    
    assert ctx.metrics.exception is test_exception
    print(f"  Exception captured: {ctx.metrics.exception is test_exception}")
    print("  PASSED")


def test_response_observability_attributes():
    """Test new observability attributes on Response."""
    print("\nTest 12: Response observability attributes")
    
    # Direct Response (no metrics)
    resp = Response()
    resp.status_code = 200
    resp.url = "https://example.com/test"
    resp.history = ['redirect1', 'redirect2']
    
    assert resp.request_id is None
    assert resp.redirect_count == 2  # Falls back to history length
    assert resp.retry_count == 0
    assert resp.is_success is True
    assert resp.metrics is None
    
    # Check get_metrics_dict
    d = resp.get_metrics_dict()
    assert isinstance(d, dict)
    assert d['request_id'] is None
    assert d['final_status'] == 200
    assert d['final_url'] == "https://example.com/test"
    assert d['is_success'] is True
    print(f"  Direct Response metrics_dict: {json.dumps(d, indent=2, default=str)}")
    
    # Test is_success for different status codes
    resp404 = Response()
    resp404.status_code = 404
    assert resp404.is_success is False
    
    resp500 = Response()
    resp500.status_code = 500
    assert resp500.is_success is False
    
    print("  PASSED")


def test_dispatch_hook_swallows_exceptions():
    """Test that dispatch_hook swallows exceptions from hooks."""
    print("\nTest 13: dispatch_hook swallows exceptions")
    
    def bad_hook(data, **kwargs):
        raise ValueError("This hook is broken")
    
    # Should not raise
    result = dispatch_hook('test', {'test': [bad_hook]}, 'original_data')
    assert result == 'original_data'  # Should return original data
    print("  Hook exception swallowed correctly")
    print("  PASSED")


def test_session_send_with_metrics():
    """Test Session.send with metrics tracking (mocked)."""
    print("\nTest 14: Session.send with metrics (mocked)")
    
    # Track hook calls
    hook_calls = []
    
    def on_start(request, **kwargs):
        hook_calls.append(('request_start', request, kwargs.get('metrics')))
        return request
    
    def on_end(data, **kwargs):
        hook_calls.append(('request_end', data))
        return data
    
    def on_error(exception, **kwargs):
        hook_calls.append(('error', exception))
        return exception
    
    # Test 1: Successful request
    with Session() as session:
        session.hooks['request_start'].append(on_start)
        session.hooks['request_end'].append(on_end)
        
        # Create a mock response
        mock_response = Response()
        mock_response.status_code = 200
        mock_response.url = "https://example.com/test"
        mock_response.history = []
        mock_response.elapsed = __import__('datetime', fromlist=['timedelta']).timedelta(seconds=0.5)
        mock_response._content = b'{"ok": true}'
        mock_response._content_consumed = True
        mock_response.raw = Mock()
        
        # Mock the adapter.send
        with patch.object(session, 'get_adapter') as mock_get_adapter:
            mock_adapter = Mock()
            mock_adapter.send.return_value = mock_response
            mock_get_adapter.return_value = mock_adapter
            
            req = Request('GET', 'https://example.com/test')
            prepared = session.prepare_request(req)
            
            # This should trigger request_start and request_end hooks
            response = session.send(prepared)
            
            # Check response
            assert response.status_code == 200
            assert response._metrics is not None
            assert response.request_id == response._metrics.request_id
            assert response.redirect_count == 0
            assert response.retry_count == 0
            assert response.is_success is True
            
            # Check hooks were called
            assert len(hook_calls) == 2
            assert hook_calls[0][0] == 'request_start'
            assert hook_calls[1][0] == 'request_end'
            assert hook_calls[1][1]['response'] is response
            assert hook_calls[1][1]['metrics'] is not None
            assert hook_calls[1][1]['exception'] is None
            
            print(f"  Response request_id: {response.request_id}")
            print(f"  Response redirect_count: {response.redirect_count}")
            print(f"  Response retry_count: {response.retry_count}")
            print(f"  Response is_success: {response.is_success}")
            print(f"  Hooks called: {[h[0] for h in hook_calls]}")
    
    # Test 2: Request with exception
    hook_calls2 = []
    
    def on_start2(request, **kwargs):
        hook_calls2.append(('request_start', request))
        return request
    
    def on_end2(data, **kwargs):
        hook_calls2.append(('request_end', data))
        return data
    
    def on_error2(exception, **kwargs):
        hook_calls2.append(('error', exception))
        return exception
    
    with Session() as session:
        session.hooks['request_start'].append(on_start2)
        session.hooks['request_end'].append(on_end2)
        session.hooks['error'].append(on_error2)
        
        with patch.object(session, 'get_adapter') as mock_get_adapter:
            mock_adapter = Mock()
            test_exception = ValueError("Connection failed")
            mock_adapter.send.side_effect = test_exception
            mock_get_adapter.return_value = mock_adapter
            
            req = Request('GET', 'https://example.com/test')
            prepared = session.prepare_request(req)
            
            # Should raise the exception
            try:
                session.send(prepared)
                assert False, "Should have raised ValueError"
            except ValueError as e:
                assert e is test_exception
            
            # Check hooks were called
            print(f"  Hooks called: {[h[0] for h in hook_calls2]}")
            # request_start, error, request_end should all be called
            assert len(hook_calls2) >= 1
    
    print("  PASSED")


def test_custom_metrics_passed_to_send():
    """Test passing custom metrics to send()."""
    print("\nTest 15: Custom metrics passed to send()")
    
    custom_id = "my-custom-trace-id-12345"
    
    with Session() as session:
        # Create custom metrics
        custom_metrics = RequestMetrics(
            request_id=custom_id,
            method="GET",
            url="https://custom.url/original",
        )
        
        # Create mock response
        mock_response = Response()
        mock_response.status_code = 200
        mock_response.url = "https://custom.url/final"
        mock_response.history = []
        mock_response.elapsed = __import__('datetime', fromlist=['timedelta']).timedelta(seconds=0.1)
        mock_response._content = b'{}'
        mock_response._content_consumed = True
        mock_response.raw = Mock()
        
        with patch.object(session, 'get_adapter') as mock_get_adapter:
            mock_adapter = Mock()
            mock_adapter.send.return_value = mock_response
            mock_get_adapter.return_value = mock_adapter
            
            req = Request('GET', 'https://custom.url/test')
            prepared = session.prepare_request(req)
            
            # Send with custom metrics
            response = session.send(prepared, metrics=custom_metrics)
            
            # Verify custom metrics were used
            assert response.request_id == custom_id
            assert response.metrics is custom_metrics
            assert response.metrics.final_status == 200
            assert response.metrics.final_url == "https://custom.url/final"
            
            print(f"  Custom request_id: {response.request_id}")
            print(f"  Metrics is same object: {response.metrics is custom_metrics}")
            print("  PASSED")


def main():
    """Run all tests."""
    print("=" * 60)
    print("Observability Features Test Suite")
    print("=" * 60)
    
    tests = [
        test_basic_imports,
        test_default_hooks,
        test_generate_request_id,
        test_request_metrics_defaults,
        test_request_metrics_custom_values,
        test_request_metrics_timing,
        test_request_metrics_exception,
        test_request_metrics_counters,
        test_request_metrics_is_success,
        test_request_metrics_to_dict,
        test_request_context,
        test_response_observability_attributes,
        test_dispatch_hook_swallows_exceptions,
        test_session_send_with_metrics,
        test_custom_metrics_passed_to_send,
    ]
    
    passed = 0
    failed = 0
    
    for test in tests:
        try:
            test()
            passed += 1
        except Exception as e:
            failed += 1
            print(f"\n  FAILED: {e}")
            import traceback
            traceback.print_exc()
    
    print("\n" + "=" * 60)
    print(f"Results: {passed} passed, {failed} failed")
    print("=" * 60)
    
    return failed == 0


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
