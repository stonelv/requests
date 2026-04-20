"""
requests.middleware
~~~~~~~~~~~~~~~~~~~

This module provides the middleware system for Requests.

Middleware allows users to register processors that can modify
PreparedRequest before sending and Response after receiving.

Example usage:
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

    # Or use function-based middleware:
    def add_header(request, **kwargs):
        request.headers['X-Custom'] = 'value'
        return request

    session.middleware.append(add_header)
"""
from .compat import Callable
from .exceptions import RequestException


class BaseMiddleware:
    """Base class for middleware.

    Subclasses can override process_request and/or process_response
    to implement custom behavior.
    """

    def process_request(self, request, **kwargs):
        """Process a PreparedRequest before it is sent.

        :param request: The PreparedRequest to process
        :param kwargs: Additional arguments passed to the middleware
        :return: The modified PreparedRequest, or None to use the original
        """
        return request

    def process_response(self, response, **kwargs):
        """Process a Response after it is received.

        :param response: The Response to process
        :param kwargs: Additional arguments passed to the middleware
        :return: The modified Response, or None to use the original
        """
        return response


class MiddlewareException(RequestException):
    """Exception raised when middleware processing fails.

    This exception wraps exceptions raised by middleware to provide
    additional context about which middleware failed.
    """

    def __init__(self, message, middleware=None, original_exception=None):
        super().__init__(message)
        self.middleware = middleware
        self.original_exception = original_exception


def default_middleware():
    """Return the default middleware list (empty)."""
    return []


def is_middleware(obj):
    """Check if an object is a valid middleware.

    An object is considered a valid middleware if:
    1. It is an instance of BaseMiddleware, or
    2. It is a callable (function-based middleware)

    Function-based middleware is called with the request/response as
    the first argument. If it accepts a 'request' keyword argument,
    it is treated as a request middleware. If it accepts a 'response'
    keyword argument, it is treated as a response middleware. If it
    accepts neither, it is treated as both (called with request first,
    then response).
    """
    if isinstance(obj, BaseMiddleware):
        return True
    if isinstance(obj, Callable):
        return True
    return False


def dispatch_request_middleware(middleware_list, request, **kwargs):
    """Dispatch request middleware in order.

    :param middleware_list: List of middleware to dispatch
    :param request: The PreparedRequest to process
    :param kwargs: Additional arguments to pass to middleware
    :return: The processed PreparedRequest
    """
    for middleware in middleware_list:
        try:
            if isinstance(middleware, BaseMiddleware):
                result = middleware.process_request(request, **kwargs)
            elif isinstance(middleware, Callable):
                result = middleware(request, **kwargs)
            else:
                continue

            if result is not None:
                request = result
        except Exception as e:
            raise MiddlewareException(
                f"Middleware {middleware!r} failed during request processing",
                middleware=middleware,
                original_exception=e,
            ) from e

    return request


def dispatch_response_middleware(middleware_list, response, **kwargs):
    """Dispatch response middleware in reverse order.

    Response middleware is dispatched in reverse order to create
    an onion-like layer effect.

    :param middleware_list: List of middleware to dispatch
    :param response: The Response to process
    :param kwargs: Additional arguments to pass to middleware
    :return: The processed Response
    """
    for middleware in reversed(middleware_list):
        try:
            if isinstance(middleware, BaseMiddleware):
                result = middleware.process_response(response, **kwargs)
            elif isinstance(middleware, Callable):
                result = middleware(response, **kwargs)
            else:
                continue

            if result is not None:
                response = result
        except Exception as e:
            raise MiddlewareException(
                f"Middleware {middleware!r} failed during response processing",
                middleware=middleware,
                original_exception=e,
            ) from e

    return response


def merge_middleware(request_middleware, session_middleware):
    """Merge request-level and session-level middleware.

    Session-level middleware runs first (onion outer layer),
    then request-level middleware runs (onion inner layer).

    For responses, the order is reversed: request-level runs first,
    then session-level.

    :param request_middleware: Middleware specified for this request
    :param session_middleware: Middleware registered on the session
    :return: Combined middleware list
    """
    merged = []

    if session_middleware:
        merged.extend(session_middleware)

    if request_middleware:
        merged.extend(request_middleware)

    return merged
