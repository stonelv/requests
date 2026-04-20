"""Tests for Requests middleware system."""

import pytest
from unittest import mock

import requests
from requests import BaseMiddleware, MiddlewareException
from requests.middleware import (
    default_middleware,
    dispatch_request_middleware,
    dispatch_response_middleware,
    merge_middleware,
    is_middleware,
)


class CallOrderMiddleware(BaseMiddleware):
    """Test middleware that records call order."""

    def __init__(self, name):
        self.name = name
        self.request_calls = []
        self.response_calls = []

    def process_request(self, request, **kwargs):
        self.request_calls.append(self.name)
        return request

    def process_response(self, response, **kwargs):
        self.response_calls.append(self.name)
        return response


class ErrorMiddleware(BaseMiddleware):
    """Test middleware that raises errors."""

    def __init__(self, error_type, stage="request"):
        self.error_type = error_type
        self.stage = stage

    def process_request(self, request, **kwargs):
        if self.stage == "request":
            raise self.error_type("Request error")
        return request

    def process_response(self, response, **kwargs):
        if self.stage == "response":
            raise self.error_type("Response error")
        return response


class SetHeaderMiddleware(BaseMiddleware):
    """Test middleware that modifies request headers."""

    def __init__(self, header_name, header_value):
        self.header_name = header_name
        self.header_value = header_value

    def process_request(self, request, **kwargs):
        request.headers[self.header_name] = self.header_value
        return request


class SetStatusMiddleware(BaseMiddleware):
    """Test middleware that modifies response status code."""

    def __init__(self, status_code):
        self.status_code = status_code

    def process_response(self, response, **kwargs):
        response.status_code = self.status_code
        return response


def create_mock_response(status_code=200, content=b"OK"):
    """Create a mock response."""
    response = mock.MagicMock()
    response.status_code = status_code
    response._content = content
    response.content = content
    response.history = []
    response.url = "http://test.example.com/"
    response.is_redirect = False
    response.is_permanent_redirect = False
    return response


def create_mock_adapter(response):
    """Create a mock adapter that returns the given response."""
    adapter = mock.MagicMock()
    adapter.send.return_value = response
    return adapter


class TestMiddlewareBase:
    """Tests for the middleware base classes and utilities."""

    def test_default_middleware(self):
        assert default_middleware() == []

    def test_is_middleware_base_class(self):
        class MyMiddleware(BaseMiddleware):
            pass

        assert is_middleware(MyMiddleware())

    def test_is_middleware_function(self):
        def my_middleware(request, **kwargs):
            return request

        assert is_middleware(my_middleware)

    def test_is_middleware_invalid(self):
        assert not is_middleware("not a middleware")
        assert not is_middleware(123)
        assert not is_middleware({})

    def test_merge_middleware_session_only(self):
        session_middleware = [CallOrderMiddleware("s1"), CallOrderMiddleware("s2")]
        merged = merge_middleware(None, session_middleware)
        assert merged == session_middleware

    def test_merge_middleware_request_only(self):
        request_middleware = [CallOrderMiddleware("r1"), CallOrderMiddleware("r2")]
        merged = merge_middleware(request_middleware, None)
        assert merged == request_middleware

    def test_merge_middleware_both(self):
        session_middleware = [CallOrderMiddleware("s1"), CallOrderMiddleware("s2")]
        request_middleware = [CallOrderMiddleware("r1"), CallOrderMiddleware("r2")]
        merged = merge_middleware(request_middleware, session_middleware)
        assert merged == [session_middleware[0], session_middleware[1], request_middleware[0], request_middleware[1]]

    def test_base_middleware_process_request_returns_request(self):
        middleware = BaseMiddleware()
        request = mock.MagicMock()
        result = middleware.process_request(request)
        assert result is request

    def test_base_middleware_process_response_returns_response(self):
        middleware = BaseMiddleware()
        response = mock.MagicMock()
        result = middleware.process_response(response)
        assert result is response


class TestMiddlewareDispatch:
    """Tests for middleware dispatch functions."""

    def test_dispatch_request_middleware_order(self):
        m1 = CallOrderMiddleware("m1")
        m2 = CallOrderMiddleware("m2")
        m3 = CallOrderMiddleware("m3")
        middleware_list = [m1, m2, m3]
        request = mock.MagicMock()

        dispatch_request_middleware(middleware_list, request)

        assert m1.request_calls == ["m1"]
        assert m2.request_calls == ["m2"]
        assert m3.request_calls == ["m3"]

    def test_dispatch_response_middleware_reverse_order(self):
        m1 = CallOrderMiddleware("m1")
        m2 = CallOrderMiddleware("m2")
        m3 = CallOrderMiddleware("m3")
        middleware_list = [m1, m2, m3]
        response = mock.MagicMock()

        dispatch_response_middleware(middleware_list, response)

        assert m1.response_calls == ["m1"]
        assert m2.response_calls == ["m2"]
        assert m3.response_calls == ["m3"]

    def test_dispatch_request_middleware_modifies_request(self):
        class ModifyMiddleware(BaseMiddleware):
            def process_request(self, request, **kwargs):
                request.modified = True
                return request

        middleware_list = [ModifyMiddleware()]
        request = mock.MagicMock()
        request.modified = False

        result = dispatch_request_middleware(middleware_list, request)

        assert result.modified is True

    def test_dispatch_response_middleware_modifies_response(self):
        class ModifyMiddleware(BaseMiddleware):
            def process_response(self, response, **kwargs):
                response.modified = True
                return response

        middleware_list = [ModifyMiddleware()]
        response = mock.MagicMock()
        response.modified = False

        result = dispatch_response_middleware(middleware_list, response)

        assert result.modified is True

    def test_dispatch_request_middleware_none_return_keeps_original(self):
        class NoneMiddleware(BaseMiddleware):
            def process_request(self, request, **kwargs):
                return None

        middleware_list = [NoneMiddleware()]
        request = mock.MagicMock()
        request.original = True

        result = dispatch_request_middleware(middleware_list, request)

        assert result is request
        assert result.original is True

    def test_dispatch_response_middleware_none_return_keeps_original(self):
        class NoneMiddleware(BaseMiddleware):
            def process_response(self, response, **kwargs):
                return None

        middleware_list = [NoneMiddleware()]
        response = mock.MagicMock()
        response.original = True

        result = dispatch_response_middleware(middleware_list, response)

        assert result is response
        assert result.original is True

    def test_dispatch_request_middleware_function_based(self):
        calls = []

        def func_middleware(request, **kwargs):
            calls.append("called")
            return request

        middleware_list = [func_middleware]
        request = mock.MagicMock()

        dispatch_request_middleware(middleware_list, request)

        assert calls == ["called"]

    def test_dispatch_response_middleware_function_based(self):
        calls = []

        def func_middleware(response, **kwargs):
            calls.append("called")
            return response

        middleware_list = [func_middleware]
        response = mock.MagicMock()

        dispatch_response_middleware(middleware_list, response)

        assert calls == ["called"]


class TestMiddlewareException:
    """Tests for middleware exception handling."""

    def test_dispatch_request_middleware_wraps_exception(self):
        class ErrorMiddlewareClass(BaseMiddleware):
            def process_request(self, request, **kwargs):
                raise ValueError("Test error")

        middleware_list = [ErrorMiddlewareClass()]
        request = mock.MagicMock()

        with pytest.raises(MiddlewareException) as exc_info:
            dispatch_request_middleware(middleware_list, request)

        assert isinstance(exc_info.value.original_exception, ValueError)

    def test_dispatch_response_middleware_wraps_exception(self):
        class ErrorMiddlewareClass(BaseMiddleware):
            def process_response(self, response, **kwargs):
                raise ValueError("Test error")

        middleware_list = [ErrorMiddlewareClass()]
        response = mock.MagicMock()

        with pytest.raises(MiddlewareException) as exc_info:
            dispatch_response_middleware(middleware_list, response)

        assert isinstance(exc_info.value.original_exception, ValueError)

    def test_middleware_exception_contains_middleware_ref(self):
        error_middleware = ErrorMiddleware(ValueError, "request")
        middleware_list = [error_middleware]
        request = mock.MagicMock()

        with pytest.raises(MiddlewareException) as exc_info:
            dispatch_request_middleware(middleware_list, request)

        assert exc_info.value.middleware is error_middleware


class TestSessionMiddleware:
    """Tests for session-level middleware integration."""

    def test_session_has_middleware_attribute(self):
        session = requests.Session()
        assert hasattr(session, "middleware")
        assert session.middleware == []

    def test_session_middleware_applied_to_request(self):
        session = requests.Session()
        middleware = SetHeaderMiddleware("X-Test", "test-value")
        session.middleware.append(middleware)

        mock_response = create_mock_response()
        mock_adapter = create_mock_adapter(mock_response)
        session.mount("http://", mock_adapter)

        session.get("http://test.example.com/")

        captured_request = mock_adapter.send.call_args[0][0]
        assert captured_request.headers.get("X-Test") == "test-value"

    def test_session_middleware_applied_to_response(self):
        session = requests.Session()
        middleware = SetStatusMiddleware(418)
        session.middleware.append(middleware)

        mock_response = create_mock_response(status_code=200)
        mock_adapter = create_mock_adapter(mock_response)
        session.mount("http://", mock_adapter)

        response = session.get("http://test.example.com/")

        assert response.status_code == 418

    def test_multiple_session_middleware_order(self):
        m1 = SetHeaderMiddleware("X-M1", "v1")
        m2 = SetHeaderMiddleware("X-M2", "v2")
        session = requests.Session()
        session.middleware.extend([m1, m2])

        mock_response = create_mock_response()
        mock_adapter = create_mock_adapter(mock_response)
        session.mount("http://", mock_adapter)

        session.get("http://test.example.com/")

        captured_request = mock_adapter.send.call_args[0][0]
        assert captured_request.headers.get("X-M1") == "v1"
        assert captured_request.headers.get("X-M2") == "v2"


class TestRequestLevelMiddleware:
    """Tests for request-level middleware integration."""

    def test_request_middleware_applied_to_request(self):
        session = requests.Session()
        middleware = SetHeaderMiddleware("X-Request-Test", "request-value")

        mock_response = create_mock_response()
        mock_adapter = create_mock_adapter(mock_response)
        session.mount("http://", mock_adapter)

        session.get("http://test.example.com/", middleware=[middleware])

        captured_request = mock_adapter.send.call_args[0][0]
        assert captured_request.headers.get("X-Request-Test") == "request-value"

    def test_request_middleware_applied_to_response(self):
        session = requests.Session()
        middleware = SetStatusMiddleware(500)

        mock_response = create_mock_response(status_code=200)
        mock_adapter = create_mock_adapter(mock_response)
        session.mount("http://", mock_adapter)

        response = session.get("http://test.example.com/", middleware=[middleware])

        assert response.status_code == 500


class TestMiddlewarePriority:
    """Tests for middleware priority and ordering."""

    def test_session_and_request_middleware_both_applied(self):
        session_middleware = SetHeaderMiddleware("X-Session", "session-value")
        request_middleware = SetHeaderMiddleware("X-Request", "request-value")

        session = requests.Session()
        session.middleware.append(session_middleware)

        mock_response = create_mock_response()
        mock_adapter = create_mock_adapter(mock_response)
        session.mount("http://", mock_adapter)

        session.get("http://test.example.com/", middleware=[request_middleware])

        captured_request = mock_adapter.send.call_args[0][0]
        assert captured_request.headers.get("X-Session") == "session-value"
        assert captured_request.headers.get("X-Request") == "request-value"

    def test_request_middleware_runs_after_session_middleware_for_requests(self):
        call_order = []

        class OrderMiddleware(BaseMiddleware):
            def __init__(self, name):
                self.name = name

            def process_request(self, request, **kwargs):
                call_order.append(self.name + "-request")
                return request

            def process_response(self, response, **kwargs):
                call_order.append(self.name + "-response")
                return response

        session_middleware = OrderMiddleware("session")
        request_middleware = OrderMiddleware("request")

        session = requests.Session()
        session.middleware.append(session_middleware)

        mock_response = create_mock_response()
        mock_adapter = create_mock_adapter(mock_response)
        session.mount("http://", mock_adapter)

        session.get("http://test.example.com/", middleware=[request_middleware])

        assert call_order == [
            "session-request",
            "request-request",
            "request-response",
            "session-response",
        ]

    def test_request_middleware_can_override_session_middleware(self):
        session_middleware = SetHeaderMiddleware("X-Override", "session-value")
        request_middleware = SetHeaderMiddleware("X-Override", "request-value")

        session = requests.Session()
        session.middleware.append(session_middleware)

        mock_response = create_mock_response()
        mock_adapter = create_mock_adapter(mock_response)
        session.mount("http://", mock_adapter)

        session.get("http://test.example.com/", middleware=[request_middleware])

        captured_request = mock_adapter.send.call_args[0][0]
        assert captured_request.headers.get("X-Override") == "request-value"


class TestMiddlewareExceptionPropagation:
    """Tests for middleware exception propagation in real requests."""

    def test_request_middleware_exception_stops_request(self):
        class FailingMiddleware(BaseMiddleware):
            def process_request(self, request, **kwargs):
                raise ValueError("Failing intentionally")

        session = requests.Session()
        session.middleware.append(FailingMiddleware())

        mock_response = create_mock_response()
        mock_adapter = create_mock_adapter(mock_response)
        session.mount("http://", mock_adapter)

        with pytest.raises(MiddlewareException):
            session.get("http://test.example.com/")

        assert not mock_adapter.send.called

    def test_response_middleware_exception_propagates(self):
        class FailingMiddleware(BaseMiddleware):
            def process_response(self, response, **kwargs):
                raise ValueError("Failing intentionally")

        session = requests.Session()
        session.middleware.append(FailingMiddleware())

        mock_response = create_mock_response()
        mock_adapter = create_mock_adapter(mock_response)
        session.mount("http://", mock_adapter)

        with pytest.raises(MiddlewareException):
            session.get("http://test.example.com/")

        assert mock_adapter.send.called

    def test_request_level_middleware_exception(self):
        class FailingMiddleware(BaseMiddleware):
            def process_request(self, request, **kwargs):
                raise ValueError("Failing intentionally")

        session = requests.Session()

        mock_response = create_mock_response()
        mock_adapter = create_mock_adapter(mock_response)
        session.mount("http://", mock_adapter)

        with pytest.raises(MiddlewareException):
            session.get("http://test.example.com/", middleware=[FailingMiddleware()])

        assert not mock_adapter.send.called

    def test_response_level_middleware_exception(self):
        class FailingMiddleware(BaseMiddleware):
            def process_response(self, response, **kwargs):
                raise ValueError("Failing intentionally")

        session = requests.Session()

        mock_response = create_mock_response()
        mock_adapter = create_mock_adapter(mock_response)
        session.mount("http://", mock_adapter)

        with pytest.raises(MiddlewareException):
            session.get("http://test.example.com/", middleware=[FailingMiddleware()])

        assert mock_adapter.send.called


class TestMiddlewareWithPreparedRequest:
    """Tests for middleware with PreparedRequest directly."""

    def test_middleware_applied_to_prepared_request(self):
        session = requests.Session()
        middleware = SetHeaderMiddleware("X-Prepared", "prepared-value")
        session.middleware.append(middleware)

        mock_response = create_mock_response()
        mock_adapter = create_mock_adapter(mock_response)
        session.mount("http://", mock_adapter)

        request = requests.Request("GET", "http://test.example.com/")
        prepared = session.prepare_request(request)

        session.send(prepared)

        captured_request = mock_adapter.send.call_args[0][0]
        assert captured_request.headers.get("X-Prepared") == "prepared-value"

    def test_middleware_applied_to_response_for_send(self):
        session = requests.Session()
        middleware = SetStatusMiddleware(201)
        session.middleware.append(middleware)

        mock_response = create_mock_response(status_code=200)
        mock_adapter = create_mock_adapter(mock_response)
        session.mount("http://", mock_adapter)

        request = requests.Request("GET", "http://test.example.com/")
        prepared = session.prepare_request(request)

        response = session.send(prepared)

        assert response.status_code == 201


class TestFunctionBasedMiddleware:
    """Tests for function-based middleware."""

    def test_function_based_request_middleware(self):
        def add_header(request, **kwargs):
            request.headers["X-Func-Request"] = "func-value"
            return request

        session = requests.Session()
        session.middleware.append(add_header)

        mock_response = create_mock_response()
        mock_adapter = create_mock_adapter(mock_response)
        session.mount("http://", mock_adapter)

        session.get("http://test.example.com/")

        captured_request = mock_adapter.send.call_args[0][0]
        assert captured_request.headers.get("X-Func-Request") == "func-value"

    def test_function_based_response_middleware(self):
        def modify_status(response, **kwargs):
            response.status_code = 404
            return response

        session = requests.Session()
        session.middleware.append(modify_status)

        mock_response = create_mock_response(status_code=200)
        mock_adapter = create_mock_adapter(mock_response)
        session.mount("http://", mock_adapter)

        response = session.get("http://test.example.com/")

        assert response.status_code == 404

    def test_function_based_middleware_none_return(self):
        def no_op(request, **kwargs):
            return None

        session = requests.Session()
        session.middleware.append(no_op)

        mock_response = create_mock_response()
        mock_adapter = create_mock_adapter(mock_response)
        session.mount("http://", mock_adapter)

        session.get("http://test.example.com/")

        assert mock_adapter.send.called


class TestMiddlewareSerialization:
    """Tests for middleware with session serialization (pickle)."""

    def test_session_middleware_in_attrs(self):
        assert "middleware" in requests.Session.__attrs__

    def test_session_pickle_includes_middleware(self):
        import pickle

        session = requests.Session()
        session.middleware.append(BaseMiddleware())

        pickled = pickle.dumps(session)
        unpickled = pickle.loads(pickled)

        assert hasattr(unpickled, "middleware")
        assert len(unpickled.middleware) == 1
