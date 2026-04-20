"""
Requests Observability Example
==============================

This example demonstrates the observability features added to Requests:
1. Request ID tracking
2. Redirect count tracking
3. Retry count tracking
4. Event hooks for monitoring integration
5. Metrics collection and logging

Run this example to see the observability features in action.
"""

import json
import logging

import requests
from requests import RequestMetrics, generate_request_id
from requests.adapters import HTTPAdapter

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)


def example_basic_metrics():
    """Example 1: Basic metrics tracking.
    
    Shows how to access request_id, redirect_count, and other metrics
    from the Response object.
    """
    print("\n" + "=" * 60)
    print("Example 1: Basic Metrics Tracking")
    print("=" * 60)
    
    # Make a simple request
    with requests.Session() as session:
        response = session.get("https://httpbin.org/get")
        
        # Access observability metrics
        print(f"Request ID: {response.request_id}")
        print(f"Status Code: {response.status_code}")
        print(f"Redirect Count: {response.redirect_count}")
        print(f"Retry Count: {response.retry_count}")
        print(f"Is Success: {response.is_success}")
        print(f"Elapsed Time: {response.elapsed.total_seconds():.3f}s")
        
        # Get full metrics as dictionary (great for logging)
        metrics_dict = response.get_metrics_dict()
        print(f"\nFull Metrics Dict:")
        print(json.dumps(metrics_dict, indent=2, default=str))
    
    return response


def example_event_hooks():
    """Example 2: Event hooks for monitoring integration.
    
    Shows how to use the new event hooks to integrate with monitoring
    systems like Prometheus, Datadog, New Relic, etc.
    """
    print("\n" + "=" * 60)
    print("Example 2: Event Hooks for Monitoring")
    print("=" * 60)
    
    # Define hook functions
    def on_request_start(request, **kwargs):
        """Called before sending the request."""
        metrics = kwargs.get('metrics')
        logger.info(
            f"[HOOK] request_start: {request.method} {request.url} "
            f"(request_id={metrics.request_id if metrics else 'N/A'})"
        )
        # Could increment Prometheus counter here:
        # requests_total.labels(method=request.method).inc()
    
    def on_request_end(data, **kwargs):
        """Called after request completes (success or error)."""
        response = data.get('response')
        exception = data.get('exception')
        metrics = data.get('metrics')
        
        if response:
            logger.info(
                f"[HOOK] request_end: Success - "
                f"status={response.status_code}, "
                f"elapsed={metrics.elapsed.total_seconds():.3f}s, "
                f"redirects={metrics.redirect_count}"
            )
            # Could record Prometheus histogram here:
            # requests_duration.labels(status=response.status_code).observe(elapsed)
        else:
            logger.error(
                f"[HOOK] request_end: Failed - "
                f"error={type(exception).__name__}: {exception}"
            )
    
    def on_redirect(data, **kwargs):
        """Called when a redirect occurs."""
        response = data.get('response')
        metrics = data.get('metrics')
        logger.info(
            f"[HOOK] redirect: {response.status_code} -> {response.headers.get('location')} "
            f"(redirect_count={metrics.redirect_count})"
        )
    
    def on_error(exception, **kwargs):
        """Called when a request fails with an exception."""
        logger.error(
            f"[HOOK] error: {type(exception).__name__}: {exception}"
        )
    
    # Create a session with hooks
    with requests.Session() as session:
        # Register hooks at the session level (applies to all requests)
        session.hooks['request_start'].append(on_request_start)
        session.hooks['request_end'].append(on_request_end)
        session.hooks['redirect'].append(on_redirect)
        session.hooks['error'].append(on_error)
        
        # Make a request that will redirect (httpbin.org/redirect-to)
        print("\nMaking request to httpbin.org (with potential redirects)...")
        try:
            response = session.get(
                "https://httpbin.org/redirect/2",  # Redirects 2 times
                timeout=10
            )
            print(f"\nFinal Status: {response.status_code}")
            print(f"Final URL: {response.url}")
            print(f"Redirect Count: {response.redirect_count}")
        except Exception as e:
            print(f"Request failed: {e}")
    
    return session


def example_custom_request_id():
    """Example 3: Using custom request IDs.
    
    Shows how to pass your own request ID for distributed tracing.
    """
    print("\n" + "=" * 60)
    print("Example 3: Custom Request ID for Distributed Tracing")
    print("=" * 60)
    
    # Generate or receive a request ID from upstream
    # This could come from HTTP headers like X-Request-ID in a web service
    upstream_request_id = generate_request_id()
    print(f"Upstream Request ID: {upstream_request_id}")
    
    # Create custom metrics with our own request ID
    custom_metrics = RequestMetrics(
        request_id=upstream_request_id,
        method="GET",
        url="https://httpbin.org/headers",
    )
    
    with requests.Session() as session:
        # Prepare request manually to pass custom metrics
        req = requests.Request(
            'GET',
            'https://httpbin.org/headers',
            headers={'X-Request-ID': upstream_request_id}
        )
        prepared = session.prepare_request(req)
        
        # Send with custom metrics
        response = session.send(prepared, metrics=custom_metrics)
        
        print(f"Response Request ID: {response.request_id}")
        print(f"Request IDs match: {response.request_id == upstream_request_id}")
        print(f"Server received headers: {json.dumps(response.json(), indent=2)}")
    
    return response


def example_integration_with_monitoring():
    """Example 4: Integration pattern for monitoring systems.
    
    Shows a real-world pattern for integrating with Prometheus, Datadog, etc.
    """
    print("\n" + "=" * 60)
    print("Example 4: Monitoring Integration Pattern")
    print("=" * 60)
    
    # Mock monitoring client (like Prometheus, Datadog, New Relic)
    class MockMonitoringClient:
        def __init__(self):
            self.metrics = []
        
        def increment_counter(self, name, labels=None):
            print(f"  [MONITORING] Counter increment: {name} labels={labels}")
            self.metrics.append({'type': 'counter', 'name': name, 'labels': labels})
        
        def record_histogram(self, name, value, labels=None):
            print(f"  [MONITORING] Histogram record: {name} = {value} labels={labels}")
            self.metrics.append({'type': 'histogram', 'name': name, 'value': value, 'labels': labels})
    
    monitoring = MockMonitoringClient()
    
    # Create hook factory that captures the monitoring client
    def create_monitoring_hooks(monitoring_client):
        def on_request_start(request, **kwargs):
            metrics = kwargs.get('metrics')
            monitoring_client.increment_counter(
                'requests_in_flight',
                labels={'method': request.method}
            )
        
        def on_request_end(data, **kwargs):
            response = data.get('response')
            exception = data.get('exception')
            metrics = data.get('metrics')
            
            # Decrement in-flight counter
            method = metrics.method if metrics else 'UNKNOWN'
            monitoring_client.increment_counter(
                'requests_in_flight',
                labels={'method': method}
            )
            monitoring_client.increment_counter(
                'requests_in_flight',
                labels={'method': method}
            )  # This is a mock, in real code you'd decrement
            
            # Record completion metrics
            if response:
                status = response.status_code
                status_bucket = f"{str(status)[:1]}xx"  # 2xx, 3xx, 4xx, 5xx
                
                monitoring_client.increment_counter(
                    'requests_total',
                    labels={'method': method, 'status': str(status), 'bucket': status_bucket}
                )
                
                monitoring_client.record_histogram(
                    'requests_duration_seconds',
                    metrics.elapsed.total_seconds(),
                    labels={'method': method, 'status_bucket': status_bucket}
                )
                
                if metrics.redirect_count > 0:
                    monitoring_client.record_histogram(
                        'requests_redirect_count',
                        metrics.redirect_count,
                        labels={'method': method}
                    )
            else:
                error_type = type(exception).__name__ if exception else 'UNKNOWN'
                monitoring_client.increment_counter(
                    'requests_errors_total',
                    labels={'method': method, 'error_type': error_type}
                )
        
        return on_request_start, on_request_end
    
    # Create hooks
    on_start, on_end = create_monitoring_hooks(monitoring)
    
    # Use the hooks
    with requests.Session() as session:
        session.hooks['request_start'].append(on_start)
        session.hooks['request_end'].append(on_end)
        
        print("\nMaking requests to demonstrate monitoring...")
        
        # Successful request
        print("\n1. Successful request:")
        try:
            response = session.get("https://httpbin.org/status/200", timeout=10)
            print(f"   Status: {response.status_code}")
        except Exception as e:
            print(f"   Error: {e}")
        
        # Request with redirects
        print("\n2. Request with redirects:")
        try:
            response = session.get("https://httpbin.org/redirect/1", timeout=10)
            print(f"   Status: {response.status_code}, Redirects: {response.redirect_count}")
        except Exception as e:
            print(f"   Error: {e}")
        
        # Request that returns 404
        print("\n3. Request returning 404:")
        try:
            response = session.get("https://httpbin.org/status/404", timeout=10)
            print(f"   Status: {response.status_code}")
        except Exception as e:
            print(f"   Error: {e}")
    
    print(f"\nTotal metrics recorded: {len(monitoring.metrics)}")
    return monitoring


def example_logging_integration():
    """Example 5: Structured logging integration.
    
    Shows how to integrate with structured logging systems.
    """
    print("\n" + "=" * 60)
    print("Example 5: Structured Logging Integration")
    print("=" * 60)
    
    # Create a logging hook that includes all metrics
    def structured_logging_hook(data, **kwargs):
        """Hook that logs in JSON format for ELK/CloudWatch/etc."""
        response = data.get('response')
        exception = data.get('exception')
        metrics = data.get('metrics')
        
        log_entry = {
            'event': 'request_completed',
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
                'retry_count': metrics.retry_count if metrics else 0,
            })
        else:
            log_entry.update({
                'status': 'error',
                'error_type': type(exception).__name__ if exception else None,
                'error_message': str(exception) if exception else None,
            })
        
        # In production, use a proper JSON logger
        print(f"\n[STRUCTURED LOG] {json.dumps(log_entry, default=str)}")
    
    with requests.Session() as session:
        session.hooks['request_end'].append(structured_logging_hook)
        
        print("\nMaking requests that will be logged...")
        response = session.get("https://httpbin.org/get", timeout=10)
        
        print(f"\nDirect access to metrics:")
        print(f"  request_id: {response.request_id}")
        print(f"  redirect_count: {response.redirect_count}")
        print(f"  retry_count: {response.retry_count}")
        print(f"  is_success: {response.is_success}")
        
        # Full metrics dict for logging
        metrics_dict = response.get_metrics_dict()
        print(f"\nFull metrics for logging:")
        for key, value in metrics_dict.items():
            print(f"  {key}: {value}")
    
    return response


if __name__ == "__main__":
    print("=" * 60)
    print("Requests Observability Features Demo")
    print("=" * 60)
    print("\nThis demo shows the observability features added to Requests:")
    print("  - Request ID tracking")
    print("  - Redirect count tracking")
    print("  - Retry count tracking")
    print("  - Event hooks for monitoring integration")
    print("  - Metrics collection and structured logging")
    print("\nNote: This demo requires internet access to httpbin.org")
    
    try:
        # Run all examples
        example_basic_metrics()
        example_event_hooks()
        example_custom_request_id()
        example_integration_with_monitoring()
        example_logging_integration()
        
        print("\n" + "=" * 60)
        print("All examples completed successfully!")
        print("=" * 60)
        print("\nKey takeaways:")
        print("1. Access metrics directly from Response: response.request_id, response.redirect_count")
        print("2. Use event hooks to integrate with monitoring systems")
        print("3. Pass custom request_id for distributed tracing")
        print("4. Use response.get_metrics_dict() for structured logging")
        
    except Exception as e:
        print(f"\nDemo failed with error: {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()
