"""
requests.middleware
~~~~~~~~~~~~~~~~~~~

This module provides the middleware system for Requests.

Middleware allows users to register processors that can modify
PreparedRequest before sending and Response after receiving.

Middleware can be defined in two ways:
1. Class-based middleware: Subclass BaseMiddleware and override
   process_request and/or process_response methods.

2. Function-based middleware: Use decorators or wrapper classes to
   explicitly declare which stage the function applies to.

Example usage - Class-based:
    class AuthMiddleware(BaseMiddleware):
        def process_request(self, request, **kwargs):
            request.headers['X-Auth'] = 'token'
            return request

    class LogMiddleware(BaseMiddleware):
        def process_response(self, response, **kwargs):
            print(f'Response: {response.status_code}')
            return response

    session = Session()
    session.middleware.append(AuthMiddleware())
    session.middleware.append(LogMiddleware())

Example usage - Function-based with decorators:
    @request_middleware
    def add_custom_header(request, **kwargs):
        request.headers['X-Custom'] = 'value'
        return request

    @response_middleware
    def auto_raise(response, **kwargs):
        response.raise_for_status()
        return response

    session.middleware.append(add_custom_header)
    session.middleware.append(auto_raise)

Example usage - Function-based with wrapper classes:
    def add_header(request, **kwargs):
        request.headers['X-Header'] = 'value'
        return request

    session.middleware.append(RequestMiddleware(add_header))

Middleware stages:
- REQUEST stage: Applied before the request is sent
- RESPONSE stage: Applied after the response is received (in reverse order)

Middleware priority:
- Session-level middleware runs first (outer layer) for requests
- Request-level middleware runs after (inner layer) for requests
- For responses, the order is reversed: request-level first, then session-level

Error handling:
- Invalid middleware configurations raise TypeError immediately
- Exceptions during middleware processing are wrapped in MiddlewareException
- MiddlewareException contains the original exception and a reference to the middleware
"""
from enum import Enum

from .compat import Callable
from .exceptions import RequestException


class MiddlewareStage(Enum):
    """Middleware execution stages.

    Attributes:
        REQUEST: Applied before the request is sent
        RESPONSE: Applied after the response is received
    """

    REQUEST = "request"
    RESPONSE = "response"


class BaseMiddleware:
    """Base class for class-based middleware.

    Subclasses can override process_request and/or process_response
    to implement custom behavior.

    Example:
        class MyMiddleware(BaseMiddleware):
            def process_request(self, request, **kwargs):
                request.headers['X-Custom'] = 'value'
                return request

            def process_response(self, response, **kwargs):
                response.raise_for_status()
                return response
    """

    def process_request(self, request, **kwargs):
        """Process a PreparedRequest before it is sent.

        Override this method in subclasses to modify requests.

        :param request: The PreparedRequest to process
        :param kwargs: Additional arguments passed to the middleware
            (e.g., stream, verify, cert, proxies, timeout)
        :return: The modified PreparedRequest, or None to use the original
        """
        return request

    def process_response(self, response, **kwargs):
        """Process a Response after it is received.

        Override this method in subclasses to modify responses.
        Response middleware runs in reverse order to create an
        onion-like layer effect.

        :param response: The Response to process
        :param kwargs: Additional arguments passed to the middleware
            (e.g., stream, verify, cert, proxies, timeout)
        :return: The modified Response, or None to use the original
        """
        return response


class MiddlewareException(RequestException):
    """Exception raised when middleware processing fails.

    This exception wraps exceptions raised by middleware to provide
    additional context about which middleware failed and in which stage.

    Attributes:
        middleware: The middleware instance that failed
        original_exception: The original exception that was raised
        stage: The stage (request or response) where the exception occurred
    """

    def __init__(self, message, middleware=None, original_exception=None, stage=None):
        super().__init__(message)
        self.middleware = middleware
        self.original_exception = original_exception
        self.stage = stage


class _FunctionMiddleware:
    """Internal wrapper for function-based middleware.

    This class wraps a function and associates it with a specific stage.
    Users should use @request_middleware/@response_middleware decorators
    or RequestMiddleware/ResponseMiddleware wrapper classes instead of
    using this class directly.
    """

    def __init__(self, func, stage):
        if not isinstance(func, Callable):
            raise TypeError(f"Middleware must be callable, got {type(func).__name__}")
        if not isinstance(stage, MiddlewareStage):
            raise ValueError(f"stage must be a MiddlewareStage, got {type(stage).__name__}")

        self._func = func
        self._stage = stage
        self.__name__ = getattr(func, "__name__", repr(func))
        self.__doc__ = getattr(func, "__doc__", None)

    def __call__(self, *args, **kwargs):
        return self._func(*args, **kwargs)

    def __repr__(self):
        return f"<{self._stage.value} middleware: {self.__name__}>"


def request_middleware(func):
    """Decorator to mark a function as a request-stage middleware.

    Request middleware runs before the request is sent.

    Example:
        @request_middleware
        def add_auth_header(request, **kwargs):
            request.headers['Authorization'] = 'Bearer token'
            return request

    :param func: The function to decorate. It should accept a PreparedRequest
        as the first argument and return it (possibly modified).
    :return: A wrapped function that will be invoked only in the request stage.
    """
    return _FunctionMiddleware(func, MiddlewareStage.REQUEST)


def response_middleware(func):
    """Decorator to mark a function as a response-stage middleware.

    Response middleware runs after the response is received, in reverse
    order to create an onion-like layer effect.

    Example:
        @response_middleware
        def auto_raise_for_status(response, **kwargs):
            response.raise_for_status()
            return response

    :param func: The function to decorate. It should accept a Response
        as the first argument and return it (possibly modified).
    :return: A wrapped function that will be invoked only in the response stage.
    """
    return _FunctionMiddleware(func, MiddlewareStage.RESPONSE)


class RequestMiddleware(_FunctionMiddleware):
    """Wrapper class to explicitly declare a request-stage middleware.

    Use this class when you want to wrap an existing function without
    using a decorator.

    Example:
        def add_header(request, **kwargs):
            request.headers['X-Custom'] = 'value'
            return request

        session.middleware.append(RequestMiddleware(add_header))
    """

    def __init__(self, func):
        super().__init__(func, MiddlewareStage.REQUEST)


class ResponseMiddleware(_FunctionMiddleware):
    """Wrapper class to explicitly declare a response-stage middleware.

    Use this class when you want to wrap an existing function without
    using a decorator.

    Example:
        def log_response(response, **kwargs):
            print(f"Status: {response.status_code}")
            return response

        session.middleware.append(ResponseMiddleware(log_response))
    """

    def __init__(self, func):
        super().__init__(func, MiddlewareStage.RESPONSE)


def default_middleware():
    """Return the default middleware list (empty)."""
    return []


def is_middleware(obj):
    """Check if an object is a valid middleware.

    Valid middleware types:
    1. Instance of BaseMiddleware
    2. Instance of _FunctionMiddleware (decorated with @request_middleware/@response_middleware)
    3. Instance of RequestMiddleware or ResponseMiddleware

    Note: Bare callables (functions without decorator/wrapper) are NOT valid
    middleware. They must be explicitly marked with a decorator or wrapped
    in RequestMiddleware/ResponseMiddleware to be valid.

    :param obj: The object to check
    :return: True if the object is a valid middleware, False otherwise
    """
    if isinstance(obj, BaseMiddleware):
        return True
    if isinstance(obj, _FunctionMiddleware):
        return True
    return False


def validate_middleware(middleware):
    """Validate a single middleware instance.

    :param middleware: The middleware to validate
    :raises TypeError: If the middleware is not a valid middleware type
    """
    if not is_middleware(middleware):
        if isinstance(middleware, Callable):
            raise TypeError(
                f"Bare callable {middleware!r} is not a valid middleware. "
                f"Use @request_middleware/@response_middleware decorators, "
                f"or wrap with RequestMiddleware()/ResponseMiddleware()."
            )
        raise TypeError(
            f"Invalid middleware: {middleware!r}. "
            f"Middleware must be an instance of BaseMiddleware, "
            f"or a function decorated with @request_middleware/@response_middleware, "
            f"or wrapped with RequestMiddleware()/ResponseMiddleware()."
        )


def normalize_middleware(middleware):
    """Normalize middleware input into a validated list.

    This function handles:
    - Single middleware instance → list with one element
    - List of middleware instances → validated list
    - None → empty list

    :param middleware: A single middleware, list of middleware, or None
    :return: A validated list of middleware
    :raises TypeError: If any middleware in the list is invalid
    """
    if middleware is None:
        return []

    if is_middleware(middleware):
        return [middleware]

    if isinstance(middleware, list):
        for i, m in enumerate(middleware):
            if not is_middleware(m):
                if isinstance(m, Callable):
                    raise TypeError(
                        f"Invalid middleware at index {i}: {m!r}. "
                        f"Bare callables are not valid middleware. "
                        f"Use @request_middleware/@response_middleware decorators, "
                        f"or wrap with RequestMiddleware()/ResponseMiddleware()."
                    )
                raise TypeError(
                    f"Invalid middleware at index {i}: {m!r}. "
                    f"Middleware must be an instance of BaseMiddleware, "
                    f"or a function decorated with @request_middleware/@response_middleware, "
                    f"or wrapped with RequestMiddleware()/ResponseMiddleware()."
                )
        return middleware

    if isinstance(middleware, Callable):
        raise TypeError(
            f"Bare callable {middleware!r} is not a valid middleware. "
            f"Use @request_middleware/@response_middleware decorators, "
            f"or wrap with RequestMiddleware()/ResponseMiddleware()."
        )

    raise TypeError(
        f"Invalid middleware: {middleware!r}. "
        f"Expected a single middleware, list of middleware, or None."
    )


def _should_call_in_stage(middleware, stage):
    """Check if a middleware should be called in a given stage.

    :param middleware: The middleware to check
    :param stage: The MiddlewareStage to check against
    :return: True if the middleware should be called in this stage
    """
    if isinstance(middleware, _FunctionMiddleware):
        return middleware._stage == stage
    if isinstance(middleware, BaseMiddleware):
        return True
    return False


def dispatch_request_middleware(middleware_list, request, **kwargs):
    """Dispatch request middleware in order.

    Only middleware that applies to the REQUEST stage will be called.
    This includes:
    - BaseMiddleware instances (calls process_request method)
    - Function middleware marked with @request_middleware or RequestMiddleware

    :param middleware_list: List of middleware to dispatch
    :param request: The PreparedRequest to process
    :param kwargs: Additional arguments to pass to middleware
    :return: The processed PreparedRequest
    :raises MiddlewareException: If any middleware raises an exception
    """
    for middleware in middleware_list:
        if not _should_call_in_stage(middleware, MiddlewareStage.REQUEST):
            continue

        try:
            if isinstance(middleware, BaseMiddleware):
                result = middleware.process_request(request, **kwargs)
            elif isinstance(middleware, _FunctionMiddleware):
                result = middleware(request, **kwargs)
            else:
                continue

            if result is not None:
                request = result
        except Exception as e:
            if isinstance(e, MiddlewareException):
                raise
            raise MiddlewareException(
                f"Middleware {middleware!r} failed during request processing",
                middleware=middleware,
                original_exception=e,
                stage=MiddlewareStage.REQUEST,
            ) from e

    return request


def dispatch_response_middleware(middleware_list, response, **kwargs):
    """Dispatch response middleware in reverse order.

    Only middleware that applies to the RESPONSE stage will be called.
    Response middleware is dispatched in reverse order to create
    an onion-like layer effect.

    This includes:
    - BaseMiddleware instances (calls process_response method)
    - Function middleware marked with @response_middleware or ResponseMiddleware

    :param middleware_list: List of middleware to dispatch
    :param response: The Response to process
    :param kwargs: Additional arguments to pass to middleware
    :return: The processed Response
    :raises MiddlewareException: If any middleware raises an exception
    """
    for middleware in reversed(middleware_list):
        if not _should_call_in_stage(middleware, MiddlewareStage.RESPONSE):
            continue

        try:
            if isinstance(middleware, BaseMiddleware):
                result = middleware.process_response(response, **kwargs)
            elif isinstance(middleware, _FunctionMiddleware):
                result = middleware(response, **kwargs)
            else:
                continue

            if result is not None:
                response = result
        except Exception as e:
            if isinstance(e, MiddlewareException):
                raise
            raise MiddlewareException(
                f"Middleware {middleware!r} failed during response processing",
                middleware=middleware,
                original_exception=e,
                stage=MiddlewareStage.RESPONSE,
            ) from e

    return response


def merge_middleware(request_middleware, session_middleware):
    """Merge request-level and session-level middleware.

    This function normalizes and validates both middleware lists,
    then combines them. Session-level middleware runs first (onion outer layer),
    then request-level middleware runs (onion inner layer) for requests.

    For responses, the order is reversed: request-level runs first,
    then session-level.

    :param request_middleware: Middleware specified for this request
        (can be None, single middleware, or list)
    :param session_middleware: Middleware registered on the session
        (can be None, single middleware, or list)
    :return: Combined, normalized, and validated list of middleware
    :raises TypeError: If any middleware is invalid
    """
    session_list = normalize_middleware(session_middleware)
    request_list = normalize_middleware(request_middleware)

    return session_list + request_list
