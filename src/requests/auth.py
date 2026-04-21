"""
requests.auth
~~~~~~~~~~~~~

This module contains the authentication handlers for Requests.
"""

import hashlib
import os
import re
import threading
import time
import warnings
from base64 import b64encode

from ._internal_utils import to_native_string
from .compat import basestring, str, urlparse
from .cookies import extract_cookies_to_jar
from .utils import parse_dict_header

try:
    from urllib.parse import parse_qs, quote, urlsplit, urlunsplit
except ImportError:
    from urllib import quote
    from urlparse import parse_qs, urlsplit, urlunsplit

CONTENT_TYPE_FORM_URLENCODED = "application/x-www-form-urlencoded"
CONTENT_TYPE_MULTI_PART = "multipart/form-data"


def _basic_auth_str(username, password):
    """Returns a Basic Auth string."""

    # "I want us to put a big-ol' comment on top of it that
    # says that this behaviour is dumb but we need to preserve
    # it because people are relying on it."
    #    - Lukasa
    #
    # These are here solely to maintain backwards compatibility
    # for things like ints. This will be removed in 3.0.0.
    if not isinstance(username, basestring):
        warnings.warn(
            "Non-string usernames will no longer be supported in Requests "
            "3.0.0. Please convert the object you've passed in ({!r}) to "
            "a string or bytes object in the near future to avoid "
            "problems.".format(username),
            category=DeprecationWarning,
        )
        username = str(username)

    if not isinstance(password, basestring):
        warnings.warn(
            "Non-string passwords will no longer be supported in Requests "
            "3.0.0. Please convert the object you've passed in ({!r}) to "
            "a string or bytes object in the near future to avoid "
            "problems.".format(type(password)),
            category=DeprecationWarning,
        )
        password = str(password)
    # -- End Removal --

    if isinstance(username, str):
        username = username.encode("latin1")

    if isinstance(password, str):
        password = password.encode("latin1")

    authstr = "Basic " + to_native_string(
        b64encode(b":".join((username, password))).strip()
    )

    return authstr


class AuthBase:
    """Base class that all auth implementations derive from"""

    def __call__(self, r):
        raise NotImplementedError("Auth hooks must be callable.")


class HTTPBasicAuth(AuthBase):
    """Attaches HTTP Basic Authentication to the given Request object."""

    def __init__(self, username, password):
        self.username = username
        self.password = password

    def __eq__(self, other):
        return all(
            [
                self.username == getattr(other, "username", None),
                self.password == getattr(other, "password", None),
            ]
        )

    def __ne__(self, other):
        return not self == other

    def __call__(self, r):
        r.headers["Authorization"] = _basic_auth_str(self.username, self.password)
        return r


class HTTPProxyAuth(HTTPBasicAuth):
    """Attaches HTTP Proxy Authentication to a given Request object."""

    def __call__(self, r):
        r.headers["Proxy-Authorization"] = _basic_auth_str(self.username, self.password)
        return r


class HTTPDigestAuth(AuthBase):
    """Attaches HTTP Digest Authentication to the given Request object."""

    def __init__(self, username, password):
        self.username = username
        self.password = password
        # Keep state in per-thread local storage
        self._thread_local = threading.local()

    def init_per_thread_state(self):
        # Ensure state is initialized just once per-thread
        if not hasattr(self._thread_local, "init"):
            self._thread_local.init = True
            self._thread_local.last_nonce = ""
            self._thread_local.nonce_count = 0
            self._thread_local.chal = {}
            self._thread_local.pos = None
            self._thread_local.num_401_calls = None

    def build_digest_header(self, method, url):
        """
        :rtype: str
        """

        realm = self._thread_local.chal["realm"]
        nonce = self._thread_local.chal["nonce"]
        qop = self._thread_local.chal.get("qop")
        algorithm = self._thread_local.chal.get("algorithm")
        opaque = self._thread_local.chal.get("opaque")
        hash_utf8 = None

        if algorithm is None:
            _algorithm = "MD5"
        else:
            _algorithm = algorithm.upper()
        # lambdas assume digest modules are imported at the top level
        if _algorithm == "MD5" or _algorithm == "MD5-SESS":

            def md5_utf8(x):
                if isinstance(x, str):
                    x = x.encode("utf-8")
                return hashlib.md5(x).hexdigest()

            hash_utf8 = md5_utf8
        elif _algorithm == "SHA":

            def sha_utf8(x):
                if isinstance(x, str):
                    x = x.encode("utf-8")
                return hashlib.sha1(x).hexdigest()

            hash_utf8 = sha_utf8
        elif _algorithm == "SHA-256":

            def sha256_utf8(x):
                if isinstance(x, str):
                    x = x.encode("utf-8")
                return hashlib.sha256(x).hexdigest()

            hash_utf8 = sha256_utf8
        elif _algorithm == "SHA-512":

            def sha512_utf8(x):
                if isinstance(x, str):
                    x = x.encode("utf-8")
                return hashlib.sha512(x).hexdigest()

            hash_utf8 = sha512_utf8

        KD = lambda s, d: hash_utf8(f"{s}:{d}")  # noqa:E731

        if hash_utf8 is None:
            return None

        # XXX not implemented yet
        entdig = None
        p_parsed = urlparse(url)
        #: path is request-uri defined in RFC 2616 which should not be empty
        path = p_parsed.path or "/"
        if p_parsed.query:
            path += f"?{p_parsed.query}"

        A1 = f"{self.username}:{realm}:{self.password}"
        A2 = f"{method}:{path}"

        HA1 = hash_utf8(A1)
        HA2 = hash_utf8(A2)

        if nonce == self._thread_local.last_nonce:
            self._thread_local.nonce_count += 1
        else:
            self._thread_local.nonce_count = 1
        ncvalue = f"{self._thread_local.nonce_count:08x}"
        s = str(self._thread_local.nonce_count).encode("utf-8")
        s += nonce.encode("utf-8")
        s += time.ctime().encode("utf-8")
        s += os.urandom(8)

        cnonce = hashlib.sha1(s).hexdigest()[:16]
        if _algorithm == "MD5-SESS":
            HA1 = hash_utf8(f"{HA1}:{nonce}:{cnonce}")

        if not qop:
            respdig = KD(HA1, f"{nonce}:{HA2}")
        elif qop == "auth" or "auth" in qop.split(","):
            noncebit = f"{nonce}:{ncvalue}:{cnonce}:auth:{HA2}"
            respdig = KD(HA1, noncebit)
        else:
            # XXX handle auth-int.
            return None

        self._thread_local.last_nonce = nonce

        # XXX should the partial digests be encoded too?
        base = (
            f'username="{self.username}", realm="{realm}", nonce="{nonce}", '
            f'uri="{path}", response="{respdig}"'
        )
        if opaque:
            base += f', opaque="{opaque}"'
        if algorithm:
            base += f', algorithm="{algorithm}"'
        if entdig:
            base += f', digest="{entdig}"'
        if qop:
            base += f', qop="auth", nc={ncvalue}, cnonce="{cnonce}"'

        return f"Digest {base}"

    def handle_redirect(self, r, **kwargs):
        """Reset num_401_calls counter on redirects."""
        if r.is_redirect:
            self._thread_local.num_401_calls = 1

    def handle_401(self, r, **kwargs):
        """
        Takes the given response and tries digest-auth, if needed.

        :rtype: requests.Response
        """

        # If response is not 4xx, do not auth
        # See https://github.com/psf/requests/issues/3772
        if not 400 <= r.status_code < 500:
            self._thread_local.num_401_calls = 1
            return r

        if self._thread_local.pos is not None:
            # Rewind the file position indicator of the body to where
            # it was to resend the request.
            r.request.body.seek(self._thread_local.pos)
        s_auth = r.headers.get("www-authenticate", "")

        if "digest" in s_auth.lower() and self._thread_local.num_401_calls < 2:
            self._thread_local.num_401_calls += 1
            pat = re.compile(r"digest ", flags=re.IGNORECASE)
            self._thread_local.chal = parse_dict_header(pat.sub("", s_auth, count=1))

            # Consume content and release the original connection
            # to allow our new request to reuse the same one.
            r.content
            r.close()
            prep = r.request.copy()
            extract_cookies_to_jar(prep._cookies, r.request, r.raw)
            prep.prepare_cookies(prep._cookies)

            prep.headers["Authorization"] = self.build_digest_header(
                prep.method, prep.url
            )
            _r = r.connection.send(prep, **kwargs)
            _r.history.append(r)
            _r.request = prep

            return _r

        self._thread_local.num_401_calls = 1
        return r

    def __call__(self, r):
        # Initialize per-thread state, if needed
        self.init_per_thread_state()
        # If we have a saved nonce, skip the 401
        if self._thread_local.last_nonce:
            r.headers["Authorization"] = self.build_digest_header(r.method, r.url)
        try:
            self._thread_local.pos = r.body.tell()
        except AttributeError:
            # In the case of HTTPDigestAuth being reused and the body of
            # the previous request was a file-like object, pos has the
            # file position of the previous body. Ensure it's set to
            # None.
            self._thread_local.pos = None
        r.register_hook("response", self.handle_401)
        r.register_hook("response", self.handle_redirect)
        self._thread_local.num_401_calls = 1

        return r

    def __eq__(self, other):
        return all(
            [
                self.username == getattr(other, "username", None),
                self.password == getattr(other, "password", None),
            ]
        )

    def __ne__(self, other):
        return not self == other


class AWS4Auth(AuthBase):
    """Attaches AWS Signature Version 4 Authentication to the given Request object.
    
    AWS Signature Version 4 (SigV4) is the AWS signing protocol for adding
    authentication information to AWS API requests.
    
    :param access_key: AWS access key ID
    :param secret_key: AWS secret access key
    :param region: AWS region (e.g., 'us-east-1', 'eu-west-1')
    :param service: AWS service name (e.g., 's3', 'ec2', 'dynamodb')
    :param session_token: Optional session token for temporary credentials
    :param include_in_query: If True, include signature in query string
                              (for presigned URLs). Default is False (use headers).
    :param expires: Expiration time in seconds for presigned URLs.
                    Default is 3600 (1 hour). Maximum is 604800 (7 days).
    
    Usage::
      >>> import requests
      >>> from requests.auth import AWS4Auth
      >>> auth = AWS4Auth(
      ...     access_key='AKIAIOSFODNN7EXAMPLE',
      ...     secret_key='wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY',
      ...     region='us-east-1',
      ...     service='s3'
      ... )
      >>> r = requests.get(
      ...     'https://examplebucket.s3.amazonaws.com/test.txt',
      ...     auth=auth
      ... )
    
    For presigned URLs (query string authentication)::
      >>> auth = AWS4Auth(
      ...     access_key='AKIAIOSFODNN7EXAMPLE',
      ...     secret_key='wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY',
      ...     region='us-east-1',
      ...     service='s3',
      ...     include_in_query=True,
      ...     expires=86400
      ... )
    """
    
    ALGORITHM = 'AWS4-HMAC-SHA256'
    UNSIGNED_PAYLOAD = 'UNSIGNED-PAYLOAD'
    
    def __init__(self, access_key, secret_key, region, service,
                 session_token=None, include_in_query=False, expires=3600):
        self.access_key = access_key
        self.secret_key = secret_key
        self.region = region
        self.service = service
        self.session_token = session_token
        self.include_in_query = include_in_query
        self.expires = expires
        
        if expires < 1 or expires > 604800:
            raise ValueError(
                'expires must be between 1 and 604800 seconds (7 days)'
            )
    
    def __eq__(self, other):
        return all([
            self.access_key == getattr(other, 'access_key', None),
            self.secret_key == getattr(other, 'secret_key', None),
            self.region == getattr(other, 'region', None),
            self.service == getattr(other, 'service', None),
            self.session_token == getattr(other, 'session_token', None),
            self.include_in_query == getattr(other, 'include_in_query', None),
            self.expires == getattr(other, 'expires', None),
        ])
    
    def __ne__(self, other):
        return not self == other
    
    def _sign(self, key, msg):
        """Sign a message with a key using HMAC-SHA256."""
        import hmac
        return hmac.new(key, msg.encode('utf-8'), hashlib.sha256).digest()
    
    def _get_signature_key(self, date_stamp):
        """Generate the signing key scoped to region, service, and date."""
        key = ('AWS4' + self.secret_key).encode('utf-8')
        k_date = self._sign(key, date_stamp)
        k_region = self._sign(k_date, self.region)
        k_service = self._sign(k_region, self.service)
        k_signing = self._sign(k_service, 'aws4_request')
        return k_signing
    
    def _uri_encode(self, text):
        """URI encode according to AWS SigV4 rules.
        
        URI encode every byte except: A-Z, a-z, 0-9, '-', '.', '_', '~'
        Space is encoded as %20 (not +).
        Hexadecimal letters must be uppercase (e.g., %2F, not %2f).
        
        Note: This function does NOT encode forward slash '/'. 
        Use encode_slash parameter in higher-level methods if needed.
        """
        try:
            text = text.decode('utf-8')
        except (UnicodeDecodeError, AttributeError):
            pass
        
        if isinstance(text, str):
            text = text.encode('utf-8')
        
        hex_chars = '0123456789ABCDEF'
        result = []
        for byte in text:
            c = chr(byte)
            if ('A' <= c <= 'Z' or 'a' <= c <= 'z' or '0' <= c <= '9' or
                c in '-._~'):
                result.append(c)
            else:
                result.append('%')
                result.append(hex_chars[(byte >> 4) & 0xF])
                result.append(hex_chars[byte & 0xF])
        
        return ''.join(result)
    
    def _uri_decode(self, text):
        """URI decode a string, handling percent-encoded characters."""
        result = []
        i = 0
        while i < len(text):
            if text[i] == '%' and i + 2 < len(text):
                try:
                    result.append(chr(int(text[i+1:i+3], 16)))
                    i += 3
                    continue
                except ValueError:
                    pass
            result.append(text[i])
            i += 1
        return ''.join(result)
    
    def _normalize_and_encode_path_segment(self, segment):
        """Normalize and encode a single path segment.
        
        First decode any percent-encoded characters, then re-encode
        according to AWS SigV4 rules.
        """
        decoded = self._uri_decode(segment)
        return self._uri_encode(decoded)
    
    def _normalize_path(self, path):
        """Normalize URI path for SigV4.
        
        For S3: Do NOT normalize paths (e.g., keep double slashes).
        For other services: Remove redundant slashes and resolve . and ..
        
        Returns normalized path segments list, NOT including leading/trailing empty segments.
        """
        if not path or path == '/':
            return []
        
        raw_segments = path.split('/')
        
        if self.service == 's3':
            segments = []
            for i, seg in enumerate(raw_segments):
                if i == 0 and seg == '':
                    continue
                if i == len(raw_segments) - 1 and seg == '':
                    continue
                segments.append(seg)
            return segments
        
        segments = []
        for segment in raw_segments:
            if segment == '' or segment == '.':
                continue
            elif segment == '..':
                if segments:
                    segments.pop()
            else:
                segments.append(segment)
        
        return segments
    
    def _build_canonical_uri(self, path):
        """Build CanonicalURI according to AWS SigV4 rules.
        
        Rules:
        1. The forward slash '/' in the absolute path is NOT encoded
        2. Each path segment is individually URI-encoded
        3. First decode any percent-encoded characters, then re-encode
        4. For S3: path normalization is NOT performed
        5. For other services: path is normalized (resolve . and ..)
        
        Returns the canonical URI string, always starting with '/'.
        """
        if not path or path == '':
            return '/'
        
        segments = self._normalize_path(path)
        
        if not segments:
            return '/'
        
        encoded_segments = []
        for segment in segments:
            encoded = self._normalize_and_encode_path_segment(segment)
            encoded_segments.append(encoded)
        
        result = '/' + '/'.join(encoded_segments)
        
        if path.endswith('/') and not result.endswith('/'):
            result += '/'
        
        return result
    
    def _get_host(self, parsed_url):
        """Extract host from parsed URL, including port if non-default."""
        host = parsed_url.hostname
        if parsed_url.port:
            default_ports = {'http': 80, 'https': 443}
            if parsed_url.port != default_ports.get(parsed_url.scheme):
                host = f'{host}:{parsed_url.port}'
        return host
    
    def _parse_query_string_raw(self, query_string):
        """Parse query string preserving duplicate keys and order.
        
        Returns a list of (raw_key, raw_value) tuples.
        - If a key has no '=' (like '?acl'), value is None
        - If a key has '=' but empty value (like '?key='), value is ''
        """
        if not query_string:
            return []
        
        items = []
        for param in query_string.split('&'):
            if '=' in param:
                key, value = param.split('=', 1)
            else:
                key = param
                value = None
            
            key_decoded = self._uri_decode(key)
            if value is None:
                value_decoded = None
            else:
                value_decoded = self._uri_decode(value)
            
            items.append((key_decoded, value_decoded))
        
        return items
    
    def _build_canonical_query_string(self, r, amzdate, datestamp, signed_headers_str=None):
        """Build canonical query string according to AWS SigV4 rules.
        
        Rules:
        1. Decode any percent-encoded characters first
        2. URI-encode each name and value individually (uppercase hex)
        3. Sort alphabetically by encoded name, then by encoded value
        4. For subresources with no value (like '?acl'), use '=' with empty value
        """
        parsed = urlsplit(r.url)
        query_params = self._parse_query_string_raw(parsed.query)
        
        if self.include_in_query:
            credential = f'{self.access_key}/{datestamp}/{self.region}/{self.service}/aws4_request'
            
            query_params.append(('X-Amz-Algorithm', self.ALGORITHM))
            query_params.append(('X-Amz-Credential', credential))
            query_params.append(('X-Amz-Date', amzdate))
            query_params.append(('X-Amz-Expires', str(self.expires)))
            
            if signed_headers_str:
                query_params.append(('X-Amz-SignedHeaders', signed_headers_str))
            
            if self.session_token:
                query_params.append(('X-Amz-Security-Token', self.session_token))
        
        if not query_params and not self.include_in_query:
            return ''
        
        encoded_items = []
        for key, value in query_params:
            encoded_key = self._uri_encode(key)
            
            if value is None:
                encoded_value = ''
            else:
                encoded_value = self._uri_encode(value)
            
            encoded_items.append((encoded_key, encoded_value))
        
        encoded_items.sort(key=lambda x: (x[0], x[1]))
        
        parts = []
        for encoded_key, encoded_value in encoded_items:
            parts.append(f'{encoded_key}={encoded_value}')
        
        return '&'.join(parts)
    
    def _get_payload_hash(self, r):
        """Get the SHA256 hash of the request payload.
        
        For S3 with query-string auth: use UNSIGNED-PAYLOAD.
        Otherwise: hash the body content.
        """
        if self.service == 's3' and self.include_in_query:
            return self.UNSIGNED_PAYLOAD
        
        body = r.body or b''
        if isinstance(body, str):
            body = body.encode('utf-8')
        
        return hashlib.sha256(body).hexdigest().lower()
    
    def _get_headers_to_sign(self, r, parsed_url, amzdate):
        """Get the headers that need to be signed.
        
        Returns a dictionary of headers, and a list of signed header names.
        """
        from .structures import CaseInsensitiveDict
        
        headers = CaseInsensitiveDict(r.headers.copy() if r.headers else {})
        
        host = self._get_host(parsed_url)
        if 'host' not in headers:
            headers['host'] = host
        
        if not self.include_in_query:
            if 'x-amz-date' not in headers:
                headers['x-amz-date'] = amzdate
            
            if self.session_token and 'x-amz-security-token' not in headers:
                headers['x-amz-security-token'] = self.session_token
            
            if self.service == 's3':
                payload_hash = self._get_payload_hash(r)
                if 'x-amz-content-sha256' not in headers:
                    headers['x-amz-content-sha256'] = payload_hash
        
        signed_headers = []
        headers_to_sign = {}
        
        for header_name in sorted(headers.keys()):
            header_name_lower = header_name.lower()
            
            should_include = False
            if header_name_lower == 'host':
                should_include = True
            elif header_name_lower.startswith('x-amz-'):
                if self.include_in_query and header_name_lower in ['x-amz-content-sha256']:
                    pass
                else:
                    should_include = True
            elif header_name_lower in ['content-type', 'content-md5', 'range']:
                should_include = True
            
            if should_include:
                value = headers[header_name]
                if isinstance(value, str):
                    value = ' '.join(value.strip().split())
                headers_to_sign[header_name_lower] = value
                signed_headers.append(header_name_lower)
        
        return headers_to_sign, signed_headers
    
    def _build_canonical_headers(self, headers_to_sign):
        """Build canonical headers string.
        
        Format: lowercase(header_name):trim(value)\n
        Headers sorted alphabetically by name.
        """
        parts = []
        for header_name in sorted(headers_to_sign.keys()):
            value = headers_to_sign[header_name]
            parts.append(f'{header_name}:{value}\n')
        return ''.join(parts)
    
    def _build_signed_headers(self, signed_headers):
        """Build signed headers string.
        
        Format: lowercase(header1);lowercase(header2);...
        Sorted alphabetically.
        """
        return ';'.join(sorted(signed_headers))
    
    def _build_canonical_request(self, r, amzdate, datestamp):
        """Build the canonical request.
        
        Format:
        <HTTPMethod>\n
        <CanonicalURI>\n
        <CanonicalQueryString>\n
        <CanonicalHeaders>\n
        <SignedHeaders>\n
        <HashedPayload>
        """
        parsed = urlsplit(r.url)
        
        canonical_uri = self._build_canonical_uri(parsed.path)
        
        headers_to_sign, signed_headers = self._get_headers_to_sign(r, parsed, amzdate)
        canonical_headers = self._build_canonical_headers(headers_to_sign)
        signed_headers_str = self._build_signed_headers(signed_headers)
        
        canonical_query_string = self._build_canonical_query_string(
            r, amzdate, datestamp, signed_headers_str
        )
        
        payload_hash = self._get_payload_hash(r)
        
        canonical_request = (
            f'{r.method}\n'
            f'{canonical_uri}\n'
            f'{canonical_query_string}\n'
            f'{canonical_headers}\n'
            f'{signed_headers_str}\n'
            f'{payload_hash}'
        )
        
        return canonical_request, headers_to_sign, signed_headers_str, canonical_query_string
    
    def _build_string_to_sign(self, canonical_request, amzdate, datestamp):
        """Build the string to sign.
        
        Format:
        AWS4-HMAC-SHA256\n
        <timestamp>\n
        <scope>\n
        <SHA256(canonical_request)>
        """
        scope = f'{datestamp}/{self.region}/{self.service}/aws4_request'
        
        canonical_request_hash = hashlib.sha256(
            canonical_request.encode('utf-8')
        ).hexdigest().lower()
        
        string_to_sign = (
            f'{self.ALGORITHM}\n'
            f'{amzdate}\n'
            f'{scope}\n'
            f'{canonical_request_hash}'
        )
        
        return string_to_sign, scope
    
    def _get_timestamp_from_headers(self, r):
        """Get timestamp from headers if present, otherwise use current time."""
        headers = r.headers or {}
        
        if 'x-amz-date' in headers:
            amzdate = headers['x-amz-date']
            datestamp = amzdate[:8]
            return amzdate, datestamp
        
        if 'Date' in headers:
            from email.utils import parsedate_to_datetime
            try:
                dt = parsedate_to_datetime(headers['Date'])
                amzdate = dt.strftime('%Y%m%dT%H%M%SZ')
                datestamp = dt.strftime('%Y%m%d')
                return amzdate, datestamp
            except (ValueError, TypeError):
                pass
        
        return self._get_current_timestamp()
    
    def _get_current_timestamp(self):
        """Get current timestamp in ISO 8601 format and date stamp."""
        from datetime import datetime, timezone
        
        now = datetime.now(timezone.utc)
        amzdate = now.strftime('%Y%m%dT%H%M%SZ')
        datestamp = now.strftime('%Y%m%d')
        
        return amzdate, datestamp
    
    def _apply_signature_to_headers(self, r, signature, scope, signed_headers_str,
                                     headers_to_sign):
        """Apply signature to request headers."""
        for header_name, header_value in headers_to_sign.items():
            if header_name not in r.headers:
                r.headers[header_name] = header_value
        
        credential = f'{self.access_key}/{scope}'
        auth_header = (
            f'{self.ALGORITHM} '
            f'Credential={credential},'
            f'SignedHeaders={signed_headers_str},'
            f'Signature={signature}'
        )
        r.headers['Authorization'] = auth_header
        
        return r
    
    def _apply_signature_to_query(self, r, signature, canonical_query_string):
        """Apply signature to request URL query string."""
        parsed = urlsplit(r.url)
        
        new_query = f'{canonical_query_string}&X-Amz-Signature={signature}'
        
        new_url = urlunsplit((
            parsed.scheme,
            parsed.netloc,
            parsed.path,
            new_query,
            parsed.fragment
        ))
        
        r.url = new_url
        
        return r
    
    def __call__(self, r):
        """Sign the request."""
        amzdate, datestamp = self._get_timestamp_from_headers(r)
        
        (canonical_request, 
         headers_to_sign, 
         signed_headers_str, 
         canonical_query_string) = self._build_canonical_request(r, amzdate, datestamp)
        
        string_to_sign, scope = self._build_string_to_sign(
            canonical_request, amzdate, datestamp
        )
        
        signing_key = self._get_signature_key(datestamp)
        
        signature = self._sign(signing_key, string_to_sign).hex().lower()
        
        if self.include_in_query:
            r = self._apply_signature_to_query(r, signature, canonical_query_string)
        else:
            r = self._apply_signature_to_headers(
                r, signature, scope, signed_headers_str, headers_to_sign
            )
        
        return r
