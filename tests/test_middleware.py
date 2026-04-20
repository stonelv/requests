"""Tests for Requests middleware system."""

import pytest
from unittest import mock

import requests
from requests import (
    BaseMiddleware,
    MiddlewareException,
    MiddlewareStage,
    RequestMiddleware,
    ResponseMiddleware,
    request_middleware,
    response_middleware,
)
from requests.middleware import (
    _FunctionMiddleware,
    _should_call_in_stage,
    default_middleware,
    dispatch_request_middleware,
    dispatch_response_middleware,
    is_middleware,
    merge_middleware,
    normalize_middleware,
    validate_middleware,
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

    def test_middleware_stage_enum(self):
        assert MiddlewareStage.REQUEST.value == "request"
        assert MiddlewareStage.RESPONSE.value == "response"

    def test_is_middleware_base_class(self):
        class MyMiddleware(BaseMiddleware):
            pass

        assert is_middleware(MyMiddleware())

    def test_is_middleware_decorated_function(self):
        @request_middleware
        def my_middleware(request, **kwargs):
            return request

        assert is_middleware(my_middleware)

    def test_is_middleware_wrapped_function(self):
        def my_func(request, **kwargs):
            return request

        wrapped = RequestMiddleware(my_func)
        assert is_middleware(wrapped)

    def test_is_middleware_bare_callable_invalid(self):
        def my_func(request, **kwargs):
            return request

        assert not is_middleware(my_func)

    def test_is_middleware_invalid_types(self):
        assert not is_middleware("not a middleware")
        assert not is_middleware(123)
        assert not is_middleware({})
        assert not is_middleware([])

    def test_validate_middleware_valid(self):
        @request_middleware
        def my_middleware(request, **kwargs):
            return request

        validate_middleware(my_middleware)

    def test_validate_middleware_bare_callable_raises(self):
        def my_func(request, **kwargs):
            return request

        with pytest.raises(TypeError) as exc_info:
            validate_middleware(my_func)

        assert "Bare callable" in str(exc_info.value)
        assert "@request_middleware" in str(exc_info.value)

    def test_validate_middleware_invalid_type_raises(self):
        with pytest.raises(TypeError) as exc_info:
            validate_middleware("invalid")

        assert "Invalid middleware" in str(exc_info.value)


class TestMiddlewareNormalization:
    """Tests for middleware normalization."""

    def test_normalize_middleware_none_returns_empty_list(self):
        assert normalize_middleware(None) == []

    def test_normalize_middleware_single_middleware(self):
        @request_middleware
        def my_middleware(request, **kwargs):
            return request

        result = normalize_middleware(my_middleware)
        assert result == [my_middleware]

    def test_normalize_middleware_list_of_middleware(self):
        @request_middleware
        def m1(request, **kwargs):
            return request

        @response_middleware
        def m2(response, **kwargs):
            return response

        result = normalize_middleware([m1, m2])
        assert result == [m1, m2]

    def test_normalize_middleware_list_with_bare_callable_raises(self):
        @request_middleware
        def valid(request, **kwargs):
            return request

        def invalid(request, **kwargs):
            return request

        with pytest.raises(TypeError) as exc_info:
            normalize_middleware([valid, invalid])

        assert "index 1" in str(exc_info.value)
        assert "Bare callable" in str(exc_info.value)

    def test_normalize_middleware_list_with_invalid_type_raises(self):
        @request_middleware
        def valid(request, **kwargs):
            return request

        with pytest.raises(TypeError) as exc_info:
            normalize_middleware([valid, "invalid"])

        assert "index 1" in str(exc_info.value)

    def test_normalize_middleware_bare_callable_raises(self):
        def my_func(request, **kwargs):
            return request

        with pytest.raises(TypeError) as exc_info:
            normalize_middleware(my_func)

        assert "Bare callable" in str(exc_info.value)

    def test_normalize_middleware_invalid_type_raises(self):
        with pytest.raises(TypeError) as exc_info:
            normalize_middleware(123)

        assert "Invalid middleware" in str(exc_info.value)


class TestFunctionMiddleware:
    """Tests for function-based middleware."""

    def test_request_middleware_decorator(self):
        @request_middleware
        def my_middleware(request, **kwargs):
            return request

        assert isinstance(my_middleware, _FunctionMiddleware)
        assert my_middleware._stage == MiddlewareStage.REQUEST

    def test_response_middleware_decorator(self):
        @response_middleware
        def my_middleware(response, **kwargs):
            return response

        assert isinstance(my_middleware, _FunctionMiddleware)
        assert my_middleware._stage == MiddlewareStage.RESPONSE

    def test_request_middleware_wrapper_class(self):
        def my_func(request, **kwargs):
            return request

        wrapped = RequestMiddleware(my_func)
        assert isinstance(wrapped, _FunctionMiddleware)
        assert wrapped._stage == MiddlewareStage.REQUEST

    def test_response_middleware_wrapper_class(self):
        def my_func(response, **kwargs):
            return response

        wrapped = ResponseMiddleware(my_func)
        assert isinstance(wrapped, _FunctionMiddleware)
        assert wrapped._stage == MiddlewareStage.RESPONSE

    def test_function_middleware_callable(self):
        called = False

        @request_middleware
        def my_middleware(request, **kwargs):
            nonlocal called
            called = True
            return request

        my_middleware(mock.MagicMock())
        assert called

    def test_function_middleware_repr(self):
        @request_middleware
        def add_header(request, **kwargs):
            return request

        assert "request" in repr(add_header)
        assert "add_header" in repr(add_header)

    def test_function_middleware_non_callable_raises(self):
        with pytest.raises(TypeError):
            _FunctionMiddleware("not callable", MiddlewareStage.REQUEST)

    def test_function_middleware_invalid_stage_raises(self):
        def my_func(request, **kwargs):
            return request

        with pytest.raises(ValueError):
            _FunctionMiddleware(my_func, "invalid_stage")


class TestStageDispatch:
    """Tests for middleware stage dispatching."""

    def test_should_call_in_stage_base_middleware(self):
        m = BaseMiddleware()
        assert _should_call_in_stage(m, MiddlewareStage.REQUEST)
        assert _should_call_in_stage(m, MiddlewareStage.RESPONSE)

    def test_should_call_in_stage_request_middleware(self):
        @request_middleware
        def m(request, **kwargs):
            return request

        assert _should_call_in_stage(m, MiddlewareStage.REQUEST)
        assert not _should_call_in_stage(m, MiddlewareStage.RESPONSE)

    def test_should_call_in_stage_response_middleware(self):
        @response_middleware
        def m(response, **kwargs):
            return response

        assert _should_call_in_stage(m, MiddlewareStage.RESPONSE)
        assert not _should_call_in_stage(m, MiddlewareStage.REQUEST)

    def test_dispatch_request_middleware_only_calls_request_stage(self):
        request_calls = []
        response_calls = []

        @request_middleware
        def request_mw(request, **kwargs):
            request_calls.append("request")
            return request

        @response_middleware
        def response_mw(response, **kwargs):
            response_calls.append("response")
            return response

        middleware_list = [request_mw, response_mw]
        request = mock.MagicMock()

        dispatch_request_middleware(middleware_list, request)

        assert request_calls == ["request"]
        assert response_calls == []

    def test_dispatch_response_middleware_only_calls_response_stage(self):
        request_calls = []
        response_calls = []

        @request_middleware
        def request_mw(request, **kwargs):
            request_calls.append("request")
            return request

        @response_middleware
        def response_mw(response, **kwargs):
            response_calls.append("response")
            return response

        middleware_list = [request_mw, response_mw]
        response = mock.MagicMock()

        dispatch_response_middleware(middleware_list, response)

        assert request_calls == []
        assert response_calls == ["response"]

    def test_base_middleware_called_in_both_stages(self):
        m = CallOrderMiddleware("test")
        middleware_list = [m]

        request = mock.MagicMock()
        dispatch_request_middleware(middleware_list, request)

        response = mock.MagicMock()
        dispatch_response_middleware(middleware_list, response)

        assert m.request_calls == ["test"]
        assert m.response_calls == ["test"]

    def test_stage_dispatch_with_mixed_middleware(self):
        call_order = []

        @request_middleware
        def req1(request, **kwargs):
            call_order.append("req1-request")
            return request

        class BothMiddleware(BaseMiddleware):
            def process_request(self, request, **kwargs):
                call_order.append("both-request")
                return request

            def process_response(self, response, **kwargs):
                call_order.append("both-response")
                return response

        @response_middleware
        def resp1(response, **kwargs):
            call_order.append("resp1-response")
            return response

        middleware_list = [req1, BothMiddleware(), resp1]

        request = mock.MagicMock()
        dispatch_request_middleware(middleware_list, request)

        assert call_order == ["req1-request", "both-request"]

        call_order.clear()
        response = mock.MagicMock()
        dispatch_response_middleware(middleware_list, response)

        assert call_order == ["resp1-response", "both-response"]


class TestMergeMiddleware:
    """Tests for middleware merging."""

    def test_merge_middleware_session_only(self):
        @request_middleware
        def s1(request, **kwargs):
            return request

        @response_middleware
        def s2(response, **kwargs):
            return response

        merged = merge_middleware(None, [s1, s2])
        assert merged == [s1, s2]

    def test_merge_middleware_request_only(self):
        @request_middleware
        def r1(request, **kwargs):
            return request

        @response_middleware
        def r2(response, **kwargs):
            return response

        merged = merge_middleware([r1, r2], None)
        assert merged == [r1, r2]

    def test_merge_middleware_both(self):
        @request_middleware
        def s1(request, **kwargs):
            return request

        @response_middleware
        def s2(response, **kwargs):
            return response

        @request_middleware
        def r1(request, **kwargs):
            return request

        @response_middleware
        def r2(response, **kwargs):
            return response

        merged = merge_middleware([r1, r2], [s1, s2])
        assert merged == [s1, s2, r1, r2]

    def test_merge_middleware_validates_session_middleware(self):
        @request_middleware
        def valid(request, **kwargs):
            return request

        def invalid(request, **kwargs):
            return request

        with pytest.raises(TypeError):
            merge_middleware(None, [valid, invalid])

    def test_merge_middleware_validates_request_middleware(self):
        @request_middleware
        def valid(request, **kwargs):
            return request

        def invalid(request, **kwargs):
            return request

        with pytest.raises(TypeError):
            merge_middleware([valid, invalid], None)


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
        assert exc_info.value.stage == MiddlewareStage.REQUEST

    def test_dispatch_response_middleware_wraps_exception(self):
        class ErrorMiddlewareClass(BaseMiddleware):
            def process_response(self, response, **kwargs):
                raise ValueError("Test error")

        middleware_list = [ErrorMiddlewareClass()]
        response = mock.MagicMock()

        with pytest.raises(MiddlewareException) as exc_info:
            dispatch_response_middleware(middleware_list, response)

        assert isinstance(exc_info.value.original_exception, ValueError)
        assert exc_info.value.stage == MiddlewareStage.RESPONSE

    def test_middleware_exception_contains_middleware_ref(self):
        error_middleware = ErrorMiddleware(ValueError, "request")
        middleware_list = [error_middleware]
        request = mock.MagicMock()

        with pytest.raises(MiddlewareException) as exc_info:
            dispatch_request_middleware(middleware_list, request)

        assert exc_info.value.middleware is error_middleware

    def test_middleware_exception_rethrows_if_already_middleware_exception(self):
        original_exception = MiddlewareException("Original error")

        class RethrowMiddleware(BaseMiddleware):
            def process_request(self, request, **kwargs):
                raise original_exception

        middleware_list = [RethrowMiddleware()]
        request = mock.MagicMock()

        with pytest.raises(MiddlewareException) as exc_info:
            dispatch_request_middleware(middleware_list, request)

        assert exc_info.value is original_exception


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

    def test_session_with_invalid_middleware_raises_on_request(self):
        session = requests.Session()

        def invalid_middleware(request, **kwargs):
            return request

        session.middleware.append(invalid_middleware)

        mock_response = create_mock_response()
        mock_adapter = create_mock_adapter(mock_response)
        session.mount("http://", mock_adapter)

        with pytest.raises(TypeError) as exc_info:
            session.get("http://test.example.com/")

        assert "Bare callable" in str(exc_info.value)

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

    def test_request_level_with_invalid_middleware_raises(self):
        session = requests.Session()

        def invalid_middleware(request, **kwargs):
            return request

        mock_response = create_mock_response()
        mock_adapter = create_mock_adapter(mock_response)
        session.mount("http://", mock_adapter)

        with pytest.raises(TypeError) as exc_info:
            session.get("http://test.example.com/", middleware=[invalid_middleware])

        assert "Bare callable" in str(exc_info.value)

    def test_single_request_middleware_not_list(self):
        session = requests.Session()
        middleware = SetHeaderMiddleware("X-Single", "single-value")

        mock_response = create_mock_response()
        mock_adapter = create_mock_adapter(mock_response)
        session.mount("http://", mock_adapter)

        session.get("http://test.example.com/", middleware=middleware)

        captured_request = mock_adapter.send.call_args[0][0]
        assert captured_request.headers.get("X-Single") == "single-value"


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

    def test_middleware_exception_has_stage_info(self):
        class RequestErrorMiddleware(BaseMiddleware):
            def process_request(self, request, **kwargs):
                raise ValueError("Request error")

        session = requests.Session()
        session.middleware.append(RequestErrorMiddleware())

        mock_response = create_mock_response()
        mock_adapter = create_mock_adapter(mock_response)
        session.mount("http://", mock_adapter)

        with pytest.raises(MiddlewareException) as exc_info:
            session.get("http://test.example.com/")

        assert exc_info.value.stage == MiddlewareStage.REQUEST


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


class TestFunctionBasedMiddlewareIntegration:
    """Tests for function-based middleware integration."""

    def test_decorated_request_middleware(self):
        @request_middleware
        def add_header(request, **kwargs):
            request.headers["X-Decorated"] = "decorated-value"
            return request

        session = requests.Session()
        session.middleware.append(add_header)

        mock_response = create_mock_response()
        mock_adapter = create_mock_adapter(mock_response)
        session.mount("http://", mock_adapter)

        session.get("http://test.example.com/")

        captured_request = mock_adapter.send.call_args[0][0]
        assert captured_request.headers.get("X-Decorated") == "decorated-value"

    def test_decorated_response_middleware(self):
        @response_middleware
        def set_status(response, **kwargs):
            response.status_code = 404
            return response

        session = requests.Session()
        session.middleware.append(set_status)

        mock_response = create_mock_response(status_code=200)
        mock_adapter = create_mock_adapter(mock_response)
        session.mount("http://", mock_adapter)

        response = session.get("http://test.example.com/")

        assert response.status_code == 404

    def test_wrapped_request_middleware(self):
        def add_header(request, **kwargs):
            request.headers["X-Wrapped"] = "wrapped-value"
            return request

        session = requests.Session()
        session.middleware.append(RequestMiddleware(add_header))

        mock_response = create_mock_response()
        mock_adapter = create_mock_adapter(mock_response)
        session.mount("http://", mock_adapter)

        session.get("http://test.example.com/")

        captured_request = mock_adapter.send.call_args[0][0]
        assert captured_request.headers.get("X-Wrapped") == "wrapped-value"

    def test_wrapped_response_middleware(self):
        def set_status(response, **kwargs):
            response.status_code = 503
            return response

        session = requests.Session()
        session.middleware.append(ResponseMiddleware(set_status))

        mock_response = create_mock_response(status_code=200)
        mock_adapter = create_mock_adapter(mock_response)
        session.mount("http://", mock_adapter)

        response = session.get("http://test.example.com/")

        assert response.status_code == 503

    def test_function_middleware_only_calls_in_correct_stage(self):
        request_calls = []
        response_calls = []

        @request_middleware
        def request_only(request, **kwargs):
            request_calls.append("called")
            return request

        @response_middleware
        def response_only(response, **kwargs):
            response_calls.append("called")
            return response

        session = requests.Session()
        session.middleware.extend([request_only, response_only])

        mock_response = create_mock_response()
        mock_adapter = create_mock_adapter(mock_response)
        session.mount("http://", mock_adapter)

        session.get("http://test.example.com/")

        assert request_calls == ["called"]
        assert response_calls == ["called"]

    def test_bare_function_not_allowed_in_session(self):
        def bare_func(request, **kwargs):
            return request

        session = requests.Session()
        session.middleware.append(bare_func)

        mock_response = create_mock_response()
        mock_adapter = create_mock_adapter(mock_response)
        session.mount("http://", mock_adapter)

        with pytest.raises(TypeError):
            session.get("http://test.example.com/")

    def test_bare_function_not_allowed_in_request_parameter(self):
        def bare_func(request, **kwargs):
            return request

        session = requests.Session()

        mock_response = create_mock_response()
        mock_adapter = create_mock_adapter(mock_response)
        session.mount("http://", mock_adapter)

        with pytest.raises(TypeError):
            session.get("http://test.example.com/", middleware=[bare_func])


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
