"""
requests.adapters
~~~~~~~~~~~~~~~~~

This module contains the transport adapters that Requests uses to define
and maintain connections.
"""

import hashlib
import os.path
import socket  # noqa: F401
import threading
import time
import typing
import warnings
from abc import ABC, abstractmethod
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple, Union
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

from urllib3.exceptions import ClosedPoolError, ConnectTimeoutError
from urllib3.exceptions import HTTPError as _HTTPError
from urllib3.exceptions import InvalidHeader as _InvalidHeader
from urllib3.exceptions import (
    LocationValueError,
    MaxRetryError,
    NewConnectionError,
    ProtocolError,
)
from urllib3.exceptions import ProxyError as _ProxyError
from urllib3.exceptions import ReadTimeoutError, ResponseError
from urllib3.exceptions import SSLError as _SSLError
from urllib3.poolmanager import PoolManager, proxy_from_url
from urllib3.util import Timeout as TimeoutSauce
from urllib3.util import parse_url
from urllib3.util.retry import Retry

from .auth import _basic_auth_str
from .compat import basestring, urlparse
from .cookies import RequestsCookieJar, extract_cookies_to_jar
from .exceptions import (
    ConnectionError,
    ConnectTimeout,
    InvalidHeader,
    InvalidProxyURL,
    InvalidSchema,
    InvalidURL,
    ProxyError,
    ReadTimeout,
    RetryError,
    SSLError,
)
from .models import Response
from .structures import CaseInsensitiveDict
from .utils import (
    DEFAULT_CA_BUNDLE_PATH,
    extract_zipped_paths,
    get_auth_from_url,
    get_encoding_from_headers,
    prepend_scheme_if_needed,
    select_proxy,
    urldefragauth,
)


if typing.TYPE_CHECKING:
    from .models import PreparedRequest


class RequestFlight:
    """
    包装一个"正在飞行中"的请求。

    所有同 key 的线程共享这个对象。第一个线程执行真实请求，
    其他线程等待结果。使用 Condition 机制协调，确保同 key 只触发一次请求。

    工作机制：
    1. 第一个获取到 RequestFlight 的线程标记 in_flight = True，执行真实请求
    2. 其他线程通过 Condition 等待第一个线程完成
    3. 第一个线程完成后，设置 response/exception 并通知所有等待线程
    4. ref_count 管理 RequestFlight 的生命周期，确保只在无人使用时才删除

    关键特性：
    - 只要有线程在使用/等待这个 RequestFlight，它就不会被删除
    - 同 key 的所有线程必然使用同一个 RequestFlight 对象
    - 彻底解决"锁被删后新建"的竞态问题
    """

    __slots__ = (
        "_lock",
        "_condition",
        "_in_flight",
        "_response",
        "_exception",
        "_ref_count",
    )

    def __init__(self):
        self._lock = threading.Lock()
        self._condition = threading.Condition(self._lock)
        self._in_flight = False
        self._response = None
        self._exception = None
        self._ref_count = 0

    @property
    def in_flight(self) -> bool:
        """是否有请求正在执行中"""
        return self._in_flight

    @property
    def ref_count(self) -> int:
        """引用计数"""
        return self._ref_count

    def acquire(self) -> None:
        """增加引用计数"""
        with self._lock:
            self._ref_count += 1

    def release(self) -> bool:
        """
        减少引用计数。

        :return: 如果引用计数变为 0，返回 True（表示可以删除）
        """
        with self._lock:
            self._ref_count -= 1
            return self._ref_count == 0

    def try_start_flight(self) -> bool:
        """
        尝试开始飞行（标记为 in_flight）。

        :return: 如果成功标记（我是第一个），返回 True；如果已有请求在飞，返回 False
        """
        with self._lock:
            if self._in_flight:
                return False
            self._in_flight = True
            return True

    def set_result(self, response: Response) -> None:
        """
        设置请求结果并通知所有等待的线程。

        :param response: 成功的响应
        """
        with self._lock:
            self._response = response
            self._in_flight = False
            self._condition.notify_all()

    def set_exception(self, exception: Exception) -> None:
        """
        设置请求异常并通知所有等待的线程。

        :param exception: 发生的异常
        """
        with self._lock:
            self._exception = exception
            self._in_flight = False
            self._condition.notify_all()

    def wait_for_completion(self) -> Response:
        """
        等待请求完成。

        :return: 请求成功的 Response
        :raises: 请求失败时抛出的异常
        """
        with self._lock:
            while self._response is None and self._exception is None:
                self._condition.wait()
            
            if self._exception is not None:
                raise self._exception
            return self._response

    def get_result_if_ready(self) -> Optional[Response]:
        """
        非阻塞地获取结果（如果已就绪）。

        :return: 如果结果已就绪返回 Response，否则返回 None
        """
        with self._lock:
            if self._response is not None:
                return self._response
            if self._exception is not None:
                raise self._exception
            return None


class CacheEntry:
    __slots__ = ("response", "expires_at", "created_at")

    def __init__(self, response: Response, ttl: Optional[float] = None):
        self.response = response
        self.created_at = time.time()
        self.expires_at = self.created_at + ttl if ttl is not None else None

    @property
    def is_expired(self) -> bool:
        if self.expires_at is None:
            return False
        return time.time() > self.expires_at


class BaseCache(ABC):
    """
    缓存层抽象基类。

    所有自定义缓存实现（如 Redis、Memcached、数据库缓存等）
    都必须继承此类并实现核心抽象方法。

    注意：统计功能由 CacheAdapter 维护，缓存后端无需关心。
    """

    @abstractmethod
    def get(self, key: str) -> Optional[Response]:
        """
        获取缓存的响应。

        :param key: 缓存键
        :return: 缓存的 Response 对象，如果不存在或已过期则返回 None
        """
        pass

    @abstractmethod
    def set(self, key: str, response: Response, ttl: Optional[float] = None) -> None:
        """
        设置缓存。

        :param key: 缓存键
        :param response: 要缓存的 Response 对象
        :param ttl: 存活时间（秒），None 表示永不过期
        """
        pass

    @abstractmethod
    def delete(self, key: str) -> bool:
        """
        删除指定缓存。

        :param key: 缓存键
        :return: 如果缓存存在并被删除返回 True，否则返回 False
        """
        pass

    @abstractmethod
    def clear(self) -> None:
        """清空所有缓存。"""
        pass

    def stats(self) -> Dict[str, Any]:
        """
        获取缓存统计信息（可选实现）。

        自定义缓存后端可以选择实现此方法以提供额外的统计信息。
        CacheAdapter 会维护自己的统计信息作为兜底。

        :return: 包含统计信息的字典
        """
        return {}


class InMemoryCache(BaseCache):
    """
    内存缓存实现。

    特性：
    - LRU 淘汰策略：超过 maxsize 时淘汰最久未使用的缓存
    - TTL 过期：支持按秒设置缓存存活时间
    - 线程安全：使用 RLock 保证并发安全

    :param maxsize: 最大缓存条目数，默认 1000
    """

    def __init__(self, maxsize: int = 1000):
        self._cache: OrderedDict[str, CacheEntry] = OrderedDict()
        self._maxsize = maxsize
        self._lock = threading.RLock()
        self._hits = 0
        self._misses = 0
        self._sets = 0
        self._deletes = 0

    def _evict_if_needed(self) -> None:
        while len(self._cache) >= self._maxsize:
            self._cache.popitem(last=False)

    def _cleanup_expired(self) -> None:
        keys_to_delete = [key for key, entry in self._cache.items() if entry.is_expired]
        for key in keys_to_delete:
            del self._cache[key]

    def _copy_response(self, response: Response) -> Response:
        copied = Response()
        copied.status_code = response.status_code
        copied.headers = CaseInsensitiveDict(response.headers)
        copied.url = response.url
        copied.history = list(response.history)
        copied.encoding = response.encoding
        copied.reason = response.reason
        copied.elapsed = response.elapsed
        copied.request = response.request
        copied._content = response._content if response._content is not False else False
        copied._content_consumed = response._content_consumed
        if isinstance(response.cookies, RequestsCookieJar):
            copied.cookies = response.cookies.copy()
        else:
            copied.cookies = RequestsCookieJar()
            for cookie in response.cookies:
                copied.cookies.set_cookie(cookie)
        return copied

    def get(self, key: str) -> Optional[Response]:
        with self._lock:
            self._cleanup_expired()
            if key in self._cache:
                entry = self._cache[key]
                if not entry.is_expired:
                    self._cache.move_to_end(key)
                    return self._copy_response(entry.response)
                else:
                    del self._cache[key]
            return None

    def set(self, key: str, response: Response, ttl: Optional[float] = None) -> None:
        with self._lock:
            self._evict_if_needed()
            cached_response = self._copy_response(response)
            self._cache[key] = CacheEntry(cached_response, ttl)

    def delete(self, key: str) -> bool:
        with self._lock:
            if key in self._cache:
                del self._cache[key]
                return True
            return False

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "size": len(self._cache),
                "maxsize": self._maxsize,
            }

try:
    from urllib3.contrib.socks import SOCKSProxyManager
except ImportError:

    def SOCKSProxyManager(*args, **kwargs):
        raise InvalidSchema("Missing dependencies for SOCKS support.")


if typing.TYPE_CHECKING:
    from .models import PreparedRequest


DEFAULT_POOLBLOCK = False
DEFAULT_POOLSIZE = 10
DEFAULT_RETRIES = 0
DEFAULT_POOL_TIMEOUT = None


def _urllib3_request_context(
    request: "PreparedRequest",
    verify: "bool | str | None",
    client_cert: "typing.Tuple[str, str] | str | None",
    poolmanager: "PoolManager",
) -> "(typing.Dict[str, typing.Any], typing.Dict[str, typing.Any])":
    host_params = {}
    pool_kwargs = {}
    parsed_request_url = urlparse(request.url)
    scheme = parsed_request_url.scheme.lower()
    port = parsed_request_url.port

    cert_reqs = "CERT_REQUIRED"
    if verify is False:
        cert_reqs = "CERT_NONE"
    elif isinstance(verify, str):
        if not os.path.isdir(verify):
            pool_kwargs["ca_certs"] = verify
        else:
            pool_kwargs["ca_cert_dir"] = verify
    pool_kwargs["cert_reqs"] = cert_reqs
    if client_cert is not None:
        if isinstance(client_cert, tuple) and len(client_cert) == 2:
            pool_kwargs["cert_file"] = client_cert[0]
            pool_kwargs["key_file"] = client_cert[1]
        else:
            # According to our docs, we allow users to specify just the client
            # cert path
            pool_kwargs["cert_file"] = client_cert
    host_params = {
        "scheme": scheme,
        "host": parsed_request_url.hostname,
        "port": port,
    }
    return host_params, pool_kwargs


class BaseAdapter:
    """The Base Transport Adapter"""

    def __init__(self):
        super().__init__()

    def send(
        self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None
    ):
        """Sends PreparedRequest object. Returns Response object.

        :param request: The :class:`PreparedRequest <PreparedRequest>` being sent.
        :param stream: (optional) Whether to stream the request content.
        :param timeout: (optional) How long to wait for the server to send
            data before giving up, as a float, or a :ref:`(connect timeout,
            read timeout) <timeouts>` tuple.
        :type timeout: float or tuple
        :param verify: (optional) Either a boolean, in which case it controls whether we verify
            the server's TLS certificate, or a string, in which case it must be a path
            to a CA bundle to use
        :param cert: (optional) Any user-provided SSL certificate to be trusted.
        :param proxies: (optional) The proxies dictionary to apply to the request.
        """
        raise NotImplementedError

    def close(self):
        """Cleans up adapter specific items."""
        raise NotImplementedError


class HTTPAdapter(BaseAdapter):
    """The built-in HTTP Adapter for urllib3.

    Provides a general-case interface for Requests sessions to contact HTTP and
    HTTPS urls by implementing the Transport Adapter interface. This class will
    usually be created by the :class:`Session <Session>` class under the
    covers.

    :param pool_connections: The number of urllib3 connection pools to cache.
    :param pool_maxsize: The maximum number of connections to save in the pool.
    :param max_retries: The maximum number of retries each connection
        should attempt. Note, this applies only to failed DNS lookups, socket
        connections and connection timeouts, never to requests where data has
        made it to the server. By default, Requests does not retry failed
        connections. If you need granular control over the conditions under
        which we retry a request, import urllib3's ``Retry`` class and pass
        that instead.
    :param pool_block: Whether the connection pool should block for connections.

    Usage::

      >>> import requests
      >>> s = requests.Session()
      >>> a = requests.adapters.HTTPAdapter(max_retries=3)
      >>> s.mount('http://', a)
    """

    __attrs__ = [
        "max_retries",
        "config",
        "_pool_connections",
        "_pool_maxsize",
        "_pool_block",
    ]

    def __init__(
        self,
        pool_connections=DEFAULT_POOLSIZE,
        pool_maxsize=DEFAULT_POOLSIZE,
        max_retries=DEFAULT_RETRIES,
        pool_block=DEFAULT_POOLBLOCK,
    ):
        if max_retries == DEFAULT_RETRIES:
            self.max_retries = Retry(0, read=False)
        else:
            self.max_retries = Retry.from_int(max_retries)
        self.config = {}
        self.proxy_manager = {}

        super().__init__()

        self._pool_connections = pool_connections
        self._pool_maxsize = pool_maxsize
        self._pool_block = pool_block

        self.init_poolmanager(pool_connections, pool_maxsize, block=pool_block)

    def __getstate__(self):
        return {attr: getattr(self, attr, None) for attr in self.__attrs__}

    def __setstate__(self, state):
        # Can't handle by adding 'proxy_manager' to self.__attrs__ because
        # self.poolmanager uses a lambda function, which isn't pickleable.
        self.proxy_manager = {}
        self.config = {}

        for attr, value in state.items():
            setattr(self, attr, value)

        self.init_poolmanager(
            self._pool_connections, self._pool_maxsize, block=self._pool_block
        )

    def init_poolmanager(
        self, connections, maxsize, block=DEFAULT_POOLBLOCK, **pool_kwargs
    ):
        """Initializes a urllib3 PoolManager.

        This method should not be called from user code, and is only
        exposed for use when subclassing the
        :class:`HTTPAdapter <requests.adapters.HTTPAdapter>`.

        :param connections: The number of urllib3 connection pools to cache.
        :param maxsize: The maximum number of connections to save in the pool.
        :param block: Block when no free connections are available.
        :param pool_kwargs: Extra keyword arguments used to initialize the Pool Manager.
        """
        # save these values for pickling
        self._pool_connections = connections
        self._pool_maxsize = maxsize
        self._pool_block = block

        self.poolmanager = PoolManager(
            num_pools=connections,
            maxsize=maxsize,
            block=block,
            **pool_kwargs,
        )

    def proxy_manager_for(self, proxy, **proxy_kwargs):
        """Return urllib3 ProxyManager for the given proxy.

        This method should not be called from user code, and is only
        exposed for use when subclassing the
        :class:`HTTPAdapter <requests.adapters.HTTPAdapter>`.

        :param proxy: The proxy to return a urllib3 ProxyManager for.
        :param proxy_kwargs: Extra keyword arguments used to configure the Proxy Manager.
        :returns: ProxyManager
        :rtype: urllib3.ProxyManager
        """
        if proxy in self.proxy_manager:
            manager = self.proxy_manager[proxy]
        elif proxy.lower().startswith("socks"):
            username, password = get_auth_from_url(proxy)
            manager = self.proxy_manager[proxy] = SOCKSProxyManager(
                proxy,
                username=username,
                password=password,
                num_pools=self._pool_connections,
                maxsize=self._pool_maxsize,
                block=self._pool_block,
                **proxy_kwargs,
            )
        else:
            proxy_headers = self.proxy_headers(proxy)
            manager = self.proxy_manager[proxy] = proxy_from_url(
                proxy,
                proxy_headers=proxy_headers,
                num_pools=self._pool_connections,
                maxsize=self._pool_maxsize,
                block=self._pool_block,
                **proxy_kwargs,
            )

        return manager

    def cert_verify(self, conn, url, verify, cert):
        """Verify a SSL certificate. This method should not be called from user
        code, and is only exposed for use when subclassing the
        :class:`HTTPAdapter <requests.adapters.HTTPAdapter>`.

        :param conn: The urllib3 connection object associated with the cert.
        :param url: The requested URL.
        :param verify: Either a boolean, in which case it controls whether we verify
            the server's TLS certificate, or a string, in which case it must be a path
            to a CA bundle to use
        :param cert: The SSL certificate to verify.
        """
        if url.lower().startswith("https") and verify:
            cert_loc = None

            # Allow self-specified cert location.
            if verify is not True:
                cert_loc = verify

            if not cert_loc:
                cert_loc = extract_zipped_paths(DEFAULT_CA_BUNDLE_PATH)

            if not cert_loc or not os.path.exists(cert_loc):
                raise OSError(
                    f"Could not find a suitable TLS CA certificate bundle, "
                    f"invalid path: {cert_loc}"
                )

            conn.cert_reqs = "CERT_REQUIRED"

            if not os.path.isdir(cert_loc):
                conn.ca_certs = cert_loc
            else:
                conn.ca_cert_dir = cert_loc
        else:
            conn.cert_reqs = "CERT_NONE"
            conn.ca_certs = None
            conn.ca_cert_dir = None

        if cert:
            if not isinstance(cert, basestring):
                conn.cert_file = cert[0]
                conn.key_file = cert[1]
            else:
                conn.cert_file = cert
                conn.key_file = None
            if conn.cert_file and not os.path.exists(conn.cert_file):
                raise OSError(
                    f"Could not find the TLS certificate file, "
                    f"invalid path: {conn.cert_file}"
                )
            if conn.key_file and not os.path.exists(conn.key_file):
                raise OSError(
                    f"Could not find the TLS key file, invalid path: {conn.key_file}"
                )

    def build_response(self, req, resp):
        """Builds a :class:`Response <requests.Response>` object from a urllib3
        response. This should not be called from user code, and is only exposed
        for use when subclassing the
        :class:`HTTPAdapter <requests.adapters.HTTPAdapter>`

        :param req: The :class:`PreparedRequest <PreparedRequest>` used to generate the response.
        :param resp: The urllib3 response object.
        :rtype: requests.Response
        """
        response = Response()

        # Fallback to None if there's no status_code, for whatever reason.
        response.status_code = getattr(resp, "status", None)

        # Make headers case-insensitive.
        response.headers = CaseInsensitiveDict(getattr(resp, "headers", {}))

        # Set encoding.
        response.encoding = get_encoding_from_headers(response.headers)
        response.raw = resp
        response.reason = response.raw.reason

        if isinstance(req.url, bytes):
            response.url = req.url.decode("utf-8")
        else:
            response.url = req.url

        # Add new cookies from the server.
        extract_cookies_to_jar(response.cookies, req, resp)

        # Give the Response some context.
        response.request = req
        response.connection = self

        return response

    def build_connection_pool_key_attributes(self, request, verify, cert=None):
        """Build the PoolKey attributes used by urllib3 to return a connection.

        This looks at the PreparedRequest, the user-specified verify value,
        and the value of the cert parameter to determine what PoolKey values
        to use to select a connection from a given urllib3 Connection Pool.

        The SSL related pool key arguments are not consistently set. As of
        this writing, use the following to determine what keys may be in that
        dictionary:

        * If ``verify`` is ``True``, ``"ssl_context"`` will be set and will be the
          default Requests SSL Context
        * If ``verify`` is ``False``, ``"ssl_context"`` will not be set but
          ``"cert_reqs"`` will be set
        * If ``verify`` is a string, (i.e., it is a user-specified trust bundle)
          ``"ca_certs"`` will be set if the string is not a directory recognized
          by :py:func:`os.path.isdir`, otherwise ``"ca_cert_dir"`` will be
          set.
        * If ``"cert"`` is specified, ``"cert_file"`` will always be set. If
          ``"cert"`` is a tuple with a second item, ``"key_file"`` will also
          be present

        To override these settings, one may subclass this class, call this
        method and use the above logic to change parameters as desired. For
        example, if one wishes to use a custom :py:class:`ssl.SSLContext` one
        must both set ``"ssl_context"`` and based on what else they require,
        alter the other keys to ensure the desired behaviour.

        :param request:
            The PreparedReqest being sent over the connection.
        :type request:
            :class:`~requests.models.PreparedRequest`
        :param verify:
            Either a boolean, in which case it controls whether
            we verify the server's TLS certificate, or a string, in which case it
            must be a path to a CA bundle to use.
        :param cert:
            (optional) Any user-provided SSL certificate for client
            authentication (a.k.a., mTLS). This may be a string (i.e., just
            the path to a file which holds both certificate and key) or a
            tuple of length 2 with the certificate file path and key file
            path.
        :returns:
            A tuple of two dictionaries. The first is the "host parameters"
            portion of the Pool Key including scheme, hostname, and port. The
            second is a dictionary of SSLContext related parameters.
        """
        return _urllib3_request_context(request, verify, cert, self.poolmanager)

    def get_connection_with_tls_context(self, request, verify, proxies=None, cert=None):
        """Returns a urllib3 connection for the given request and TLS settings.
        This should not be called from user code, and is only exposed for use
        when subclassing the :class:`HTTPAdapter <requests.adapters.HTTPAdapter>`.

        :param request:
            The :class:`PreparedRequest <PreparedRequest>` object to be sent
            over the connection.
        :param verify:
            Either a boolean, in which case it controls whether we verify the
            server's TLS certificate, or a string, in which case it must be a
            path to a CA bundle to use.
        :param proxies:
            (optional) The proxies dictionary to apply to the request.
        :param cert:
            (optional) Any user-provided SSL certificate to be used for client
            authentication (a.k.a., mTLS).
        :rtype:
            urllib3.ConnectionPool
        """
        proxy = select_proxy(request.url, proxies)
        try:
            host_params, pool_kwargs = self.build_connection_pool_key_attributes(
                request,
                verify,
                cert,
            )
        except ValueError as e:
            raise InvalidURL(e, request=request)
        if proxy:
            proxy = prepend_scheme_if_needed(proxy, "http")
            proxy_url = parse_url(proxy)
            if not proxy_url.host:
                raise InvalidProxyURL(
                    "Please check proxy URL. It is malformed "
                    "and could be missing the host."
                )
            proxy_manager = self.proxy_manager_for(proxy)
            conn = proxy_manager.connection_from_host(
                **host_params, pool_kwargs=pool_kwargs
            )
        else:
            # Only scheme should be lower case
            conn = self.poolmanager.connection_from_host(
                **host_params, pool_kwargs=pool_kwargs
            )

        return conn

    def get_connection(self, url, proxies=None):
        """DEPRECATED: Users should move to `get_connection_with_tls_context`
        for all subclasses of HTTPAdapter using Requests>=2.32.2.

        Returns a urllib3 connection for the given URL. This should not be
        called from user code, and is only exposed for use when subclassing the
        :class:`HTTPAdapter <requests.adapters.HTTPAdapter>`.

        :param url: The URL to connect to.
        :param proxies: (optional) A Requests-style dictionary of proxies used on this request.
        :rtype: urllib3.ConnectionPool
        """
        warnings.warn(
            (
                "`get_connection` has been deprecated in favor of "
                "`get_connection_with_tls_context`. Custom HTTPAdapter subclasses "
                "will need to migrate for Requests>=2.32.2. Please see "
                "https://github.com/psf/requests/pull/6710 for more details."
            ),
            DeprecationWarning,
        )
        proxy = select_proxy(url, proxies)

        if proxy:
            proxy = prepend_scheme_if_needed(proxy, "http")
            proxy_url = parse_url(proxy)
            if not proxy_url.host:
                raise InvalidProxyURL(
                    "Please check proxy URL. It is malformed "
                    "and could be missing the host."
                )
            proxy_manager = self.proxy_manager_for(proxy)
            conn = proxy_manager.connection_from_url(url)
        else:
            # Only scheme should be lower case
            parsed = urlparse(url)
            url = parsed.geturl()
            conn = self.poolmanager.connection_from_url(url)

        return conn

    def close(self):
        """Disposes of any internal state.

        Currently, this closes the PoolManager and any active ProxyManager,
        which closes any pooled connections.
        """
        self.poolmanager.clear()
        for proxy in self.proxy_manager.values():
            proxy.clear()

    def request_url(self, request, proxies):
        """Obtain the url to use when making the final request.

        If the message is being sent through a HTTP proxy, the full URL has to
        be used. Otherwise, we should only use the path portion of the URL.

        This should not be called from user code, and is only exposed for use
        when subclassing the
        :class:`HTTPAdapter <requests.adapters.HTTPAdapter>`.

        :param request: The :class:`PreparedRequest <PreparedRequest>` being sent.
        :param proxies: A dictionary of schemes or schemes and hosts to proxy URLs.
        :rtype: str
        """
        proxy = select_proxy(request.url, proxies)
        scheme = urlparse(request.url).scheme

        is_proxied_http_request = proxy and scheme != "https"
        using_socks_proxy = False
        if proxy:
            proxy_scheme = urlparse(proxy).scheme.lower()
            using_socks_proxy = proxy_scheme.startswith("socks")

        url = request.path_url
        if url.startswith("//"):  # Don't confuse urllib3
            url = f"/{url.lstrip('/')}"

        if is_proxied_http_request and not using_socks_proxy:
            url = urldefragauth(request.url)

        return url

    def add_headers(self, request, **kwargs):
        """Add any headers needed by the connection. As of v2.0 this does
        nothing by default, but is left for overriding by users that subclass
        the :class:`HTTPAdapter <requests.adapters.HTTPAdapter>`.

        This should not be called from user code, and is only exposed for use
        when subclassing the
        :class:`HTTPAdapter <requests.adapters.HTTPAdapter>`.

        :param request: The :class:`PreparedRequest <PreparedRequest>` to add headers to.
        :param kwargs: The keyword arguments from the call to send().
        """
        pass

    def proxy_headers(self, proxy):
        """Returns a dictionary of the headers to add to any request sent
        through a proxy. This works with urllib3 magic to ensure that they are
        correctly sent to the proxy, rather than in a tunnelled request if
        CONNECT is being used.

        This should not be called from user code, and is only exposed for use
        when subclassing the
        :class:`HTTPAdapter <requests.adapters.HTTPAdapter>`.

        :param proxy: The url of the proxy being used for this request.
        :rtype: dict
        """
        headers = {}
        username, password = get_auth_from_url(proxy)

        if username:
            headers["Proxy-Authorization"] = _basic_auth_str(username, password)

        return headers

    def send(
        self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None
    ):
        """Sends PreparedRequest object. Returns Response object.

        :param request: The :class:`PreparedRequest <PreparedRequest>` being sent.
        :param stream: (optional) Whether to stream the request content.
        :param timeout: (optional) How long to wait for the server to send
            data before giving up, as a float, or a :ref:`(connect timeout,
            read timeout) <timeouts>` tuple.
        :type timeout: float or tuple or urllib3 Timeout object
        :param verify: (optional) Either a boolean, in which case it controls whether
            we verify the server's TLS certificate, or a string, in which case it
            must be a path to a CA bundle to use
        :param cert: (optional) Any user-provided SSL certificate to be trusted.
        :param proxies: (optional) The proxies dictionary to apply to the request.
        :rtype: requests.Response
        """

        try:
            conn = self.get_connection_with_tls_context(
                request, verify, proxies=proxies, cert=cert
            )
        except LocationValueError as e:
            raise InvalidURL(e, request=request)

        self.cert_verify(conn, request.url, verify, cert)
        url = self.request_url(request, proxies)
        self.add_headers(
            request,
            stream=stream,
            timeout=timeout,
            verify=verify,
            cert=cert,
            proxies=proxies,
        )

        chunked = not (request.body is None or "Content-Length" in request.headers)

        if isinstance(timeout, tuple):
            try:
                connect, read = timeout
                timeout = TimeoutSauce(connect=connect, read=read)
            except ValueError:
                raise ValueError(
                    f"Invalid timeout {timeout}. Pass a (connect, read) timeout tuple, "
                    f"or a single float to set both timeouts to the same value."
                )
        elif isinstance(timeout, TimeoutSauce):
            pass
        else:
            timeout = TimeoutSauce(connect=timeout, read=timeout)

        try:
            resp = conn.urlopen(
                method=request.method,
                url=url,
                body=request.body,
                headers=request.headers,
                redirect=False,
                assert_same_host=False,
                preload_content=False,
                decode_content=False,
                retries=self.max_retries,
                timeout=timeout,
                chunked=chunked,
            )

        except (ProtocolError, OSError) as err:
            raise ConnectionError(err, request=request)

        except MaxRetryError as e:
            if isinstance(e.reason, ConnectTimeoutError):
                # TODO: Remove this in 3.0.0: see #2811
                if not isinstance(e.reason, NewConnectionError):
                    raise ConnectTimeout(e, request=request)

            if isinstance(e.reason, ResponseError):
                raise RetryError(e, request=request)

            if isinstance(e.reason, _ProxyError):
                raise ProxyError(e, request=request)

            if isinstance(e.reason, _SSLError):
                # This branch is for urllib3 v1.22 and later.
                raise SSLError(e, request=request)

            raise ConnectionError(e, request=request)

        except ClosedPoolError as e:
            raise ConnectionError(e, request=request)

        except _ProxyError as e:
            raise ProxyError(e)

        except (_SSLError, _HTTPError) as e:
            if isinstance(e, _SSLError):
                # This branch is for urllib3 versions earlier than v1.22
                raise SSLError(e, request=request)
            elif isinstance(e, ReadTimeoutError):
                raise ReadTimeout(e, request=request)
            elif isinstance(e, _InvalidHeader):
                raise InvalidHeader(e, request=request)
            else:
                raise

        return self.build_response(request, resp)


class CacheAdapter(BaseAdapter):
    """
    缓存适配器。

    特性：
    - 按 URL + 参数生成缓存键（参数自动排序，保证 ?a=1&b=2 和 ?b=2&a=1 为同一键）
    - 支持 TTL 过期
    - 并发同键只触发一次真实请求（RequestFlight + Condition 机制）
    - 缓存层可替换（需实现 BaseCache 接口）
    - 支持手动失效（按 key、按 URL、全部清空）
    - 命中统计（由 CacheAdapter 自己维护，缓存后端无需关心）

    缓存键生成规则：
    1. 解析 URL，提取 scheme、netloc、path、query、fragment
    2. 对 query 参数进行排序（保证参数顺序不影响缓存键）
    3. 重新组装规范化的 URL
    4. 使用 SHA256(Method|NormalizedURL) 生成最终缓存键

    并发请求机制（RequestFlight + Condition）：
    - 每个 cache_key 有独立的 RequestFlight 对象
    - 第一个获取到 RequestFlight 的线程标记 in_flight = True，执行真实请求
    - 其他线程通过 Condition 等待第一个线程完成
    - 第一个线程完成后，设置 response/exception 并通知所有等待线程
    - ref_count 管理 RequestFlight 的生命周期：
      - 线程获取 flight 时：ref_count + 1
      - 线程释放 flight 时：ref_count - 1
      - 只有当 ref_count == 0 时，才从字典中删除此 flight
    - 关键保证：只要有线程在使用/等待这个 flight，它就不会被删除
    - 彻底解决"flight 被删后新建导致同 key 并发"的竞态问题

    :param cache: 缓存层实现，默认使用 InMemoryCache
    :param ttl: 默认存活时间（秒），默认 300 秒
    :param cache_methods: 需要缓存的 HTTP 方法，默认只缓存 GET
    :param adapter: 底层 HTTP 适配器，默认使用 HTTPAdapter
    :param kwargs: 传递给默认 HTTPAdapter 的参数
    """

    DEFAULT_TTL = 300
    _CACHEABLE_STATUS_CODES = frozenset(
        [200, 203, 204, 206, 300, 301, 404, 405, 410, 414, 501]
    )

    def __init__(
        self,
        cache: Optional[BaseCache] = None,
        ttl: Optional[float] = None,
        cache_methods: Tuple[str, ...] = ("GET",),
        adapter: Optional[HTTPAdapter] = None,
        **kwargs,
    ):
        super().__init__()
        self._cache = cache if cache is not None else InMemoryCache()
        self._ttl = ttl if ttl is not None else self.DEFAULT_TTL
        self._cache_methods = set(m.upper() for m in cache_methods)
        self._adapter = adapter if adapter is not None else HTTPAdapter(**kwargs)
        
        self._flights: Dict[str, RequestFlight] = {}
        self._flights_lock = threading.RLock()
        
        self._hits = 0
        self._misses = 0
        self._sets = 0
        self._deletes = 0
        self._stats_lock = threading.RLock()

    def _normalize_url(self, url: str) -> str:
        """
        规范化 URL：对 query 参数排序。

        保证 ?a=1&b=2 和 ?b=2&a=1 生成相同的缓存键。
        """
        parsed = urlsplit(url)
        query = parsed.query
        if query:
            params = parse_qs(query, keep_blank_values=True)
            sorted_params = sorted(params.items())
            normalized_query = urlencode(sorted_params, doseq=True)
            parsed = parsed._replace(query=normalized_query)
        return urlunsplit(parsed)

    def _get_flight(self, key: str) -> RequestFlight:
        """
        获取或创建 RequestFlight 并增加引用计数。

        原子操作：获取 flights 字典的锁 -> 检查/创建 RequestFlight -> 增加 ref_count -> 释放字典的锁。

        关键：只要有线程调用了 _get_flight，ref_count > 0，flight 就不会被删除。
        这保证了同 key 的所有线程都使用同一个 RequestFlight 对象。
        """
        with self._flights_lock:
            if key not in self._flights:
                self._flights[key] = RequestFlight()
            flight = self._flights[key]
            flight.acquire()
            return flight

    def _put_flight(self, key: str) -> None:
        """
        减少引用计数，如果计数为零则删除 flight。

        原子操作：获取 flights 字典的锁 -> 减少 ref_count -> 如果 ref_count == 0 则删除 -> 释放字典的锁。

        关键：只有当没有线程在使用/等待这个 flight（ref_count == 0）时，才会删除。
        这彻底解决了"flight 被删后新建导致同 key 并发"的竞态问题。
        """
        with self._flights_lock:
            if key not in self._flights:
                return
            flight = self._flights[key]
            if flight.release():
                del self._flights[key]

    def _generate_cache_key(self, request: "PreparedRequest") -> str:
        """
        生成缓存键。

        缓存键 = SHA256(Method|NormalizedURL)
        其中 NormalizedURL 是参数排序后的规范化 URL。
        """
        normalized_url = self._normalize_url(request.url)
        key_string = f"{request.method.upper()}|{normalized_url}"
        return hashlib.sha256(key_string.encode("utf-8")).hexdigest()

    def _should_cache(self, request: "PreparedRequest", response: Optional[Response] = None) -> bool:
        if request.method.upper() not in self._cache_methods:
            return False
        if response is not None:
            if response.status_code not in self._CACHEABLE_STATUS_CODES:
                return False
        return True

    def _record_hit(self) -> None:
        with self._stats_lock:
            self._hits += 1

    def _record_miss(self) -> None:
        with self._stats_lock:
            self._misses += 1

    def _record_set(self) -> None:
        with self._stats_lock:
            self._sets += 1

    def _record_delete(self) -> None:
        with self._stats_lock:
            self._deletes += 1

    def send(
        self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None
    ):
        if not self._should_cache(request):
            return self._adapter.send(
                request,
                stream=stream,
                timeout=timeout,
                verify=verify,
                cert=cert,
                proxies=proxies,
            )

        cache_key = self._generate_cache_key(request)
        
        cached_response = self._cache.get(cache_key)
        if cached_response is not None:
            self._record_hit()
            return cached_response

        flight = self._get_flight(cache_key)
        try:
            is_leader = flight.try_start_flight()
            
            if not is_leader:
                response = flight.wait_for_completion()
                self._record_hit()
                return response

            try:
                cached_response = self._cache.get(cache_key)
                if cached_response is not None:
                    flight.set_result(cached_response)
                    self._record_hit()
                    return cached_response

                self._record_miss()
                response = self._adapter.send(
                    request,
                    stream=stream,
                    timeout=timeout,
                    verify=verify,
                    cert=cert,
                    proxies=proxies,
                )

                if self._should_cache(request, response):
                    if not stream:
                        _ = response.content
                    self._cache.set(cache_key, response, self._ttl)
                    self._record_set()

                flight.set_result(response)
                return response
            except Exception as e:
                flight.set_exception(e)
                raise
        finally:
            self._put_flight(cache_key)

    def close(self):
        self._adapter.close()

    @property
    def cache(self) -> BaseCache:
        return self._cache

    def invalidate(self, key: str) -> bool:
        result = self._cache.delete(key)
        if result:
            self._record_delete()
        return result

    def invalidate_url(self, url: str, method: str = "GET") -> bool:
        from .models import Request
        req = Request(method=method.upper(), url=url).prepare()
        key = self._generate_cache_key(req)
        return self.invalidate(key)

    def invalidate_all(self) -> None:
        self._cache.clear()
        with self._stats_lock:
            self._hits = 0
            self._misses = 0
            self._sets = 0
            self._deletes = 0

    def stats(self) -> Dict[str, Any]:
        with self._stats_lock:
            total = self._hits + self._misses
            hit_rate = (self._hits / total * 100) if total > 0 else 0.0
            
            result = {
                "hits": self._hits,
                "misses": self._misses,
                "sets": self._sets,
                "deletes": self._deletes,
                "hit_rate": round(hit_rate, 2),
            }
            
            cache_stats = self._cache.stats()
            if cache_stats:
                result["cache_backend"] = cache_stats
            
            return result

    def __getattr__(self, name):
        return getattr(self._adapter, name)
