.. _authentication:

Authentication
==============

This document discusses using various kinds of authentication with Requests.

Many web services require authentication, and there are many different types.
Below, we outline various forms of authentication available in Requests, from
the simple to the complex.


Basic Authentication
--------------------

Many web services that require authentication accept HTTP Basic Auth. This is
the simplest kind, and Requests supports it straight out of the box.

Making requests with HTTP Basic Auth is very simple::

    >>> from requests.auth import HTTPBasicAuth
    >>> basic = HTTPBasicAuth('user', 'pass')
    >>> requests.get('https://httpbin.org/basic-auth/user/pass', auth=basic)
    <Response [200]>

In fact, HTTP Basic Auth is so common that Requests provides a handy shorthand
for using it::

    >>> requests.get('https://httpbin.org/basic-auth/user/pass', auth=('user', 'pass'))
    <Response [200]>

Providing the credentials in a tuple like this is exactly the same as the
``HTTPBasicAuth`` example above.


netrc Authentication
~~~~~~~~~~~~~~~~~~~~

If no authentication method is given with the ``auth`` argument, Requests will
attempt to get the authentication credentials for the URL's hostname from the
user's netrc file. The netrc file overrides raw HTTP authentication headers
set with `headers=`.

If credentials for the hostname are found, the request is sent with HTTP Basic
Auth.

Requests will search for the netrc file at `~/.netrc`, `~/_netrc`, or at the path
specified by the `NETRC` environment variable. `~` denotes the user's home
directory, which is `$HOME` on Unix based systems and `%USERPROFILE%` on Windows.

Usage of netrc file can be disabled by setting `trust_env` to `False` in the
Requests session::

    >>> s = requests.Session()
    >>> s.trust_env = False
    >>> s.get('https://httpbin.org/basic-auth/user/pass')

Digest Authentication
---------------------

Another very popular form of HTTP Authentication is Digest Authentication,
and Requests supports this out of the box as well::

    >>> from requests.auth import HTTPDigestAuth
    >>> url = 'https://httpbin.org/digest-auth/auth/user/pass'
    >>> requests.get(url, auth=HTTPDigestAuth('user', 'pass'))
    <Response [200]>


AWS Signature Version 4 Authentication
---------------------------------------

Requests provides built-in support for AWS Signature Version 4 (SigV4)
authentication, which is used by Amazon Web Services (AWS) APIs including
Amazon S3, EC2, DynamoDB, and many others.


Basic Usage
~~~~~~~~~~~

To use AWS SigV4 authentication, create an :class:`AWS4Auth <requests.auth.AWS4Auth>`
instance with your AWS credentials, region, and service name::

    >>> import requests
    >>> from requests.auth import AWS4Auth
    >>> auth = AWS4Auth(
    ...     access_key='AKIAIOSFODNN7EXAMPLE',
    ...     secret_key='wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY',
    ...     region='us-east-1',
    ...     service='s3'
    ... )
    >>> response = requests.get(
    ...     'https://examplebucket.s3.amazonaws.com/test.txt',
    ...     auth=auth
    ... )

The :class:`AWS4Auth <requests.auth.AWS4Auth>` class supports both header-based
authentication (default) and query string authentication for presigned URLs.


Parameters
~~~~~~~~~~

:class:`AWS4Auth <requests.auth.AWS4Auth>` accepts the following parameters:

- ``access_key``: Your AWS access key ID
- ``secret_key``: Your AWS secret access key
- ``region``: AWS region (e.g., 'us-east-1', 'eu-west-1', 'ap-northeast-1')
- ``service``: AWS service name (e.g., 's3', 'ec2', 'dynamodb', 'lambda')
- ``session_token``: Optional session token for temporary credentials (from STS)
- ``include_in_query``: If ``True``, include signature in query string for
  presigned URLs. Default is ``False`` (use headers).
- ``expires``: Expiration time in seconds for presigned URLs. Default is 3600
  (1 hour). Maximum is 604800 (7 days).


Temporary Credentials (Session Token)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

When using temporary credentials from AWS Security Token Service (STS), you
must include the session token::

    >>> auth = AWS4Auth(
    ...     access_key='ASIAXXXXXXXXXXXXXXXX',
    ...     secret_key='xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx',
    ...     region='us-east-1',
    ...     service='s3',
    ...     session_token='FwoGZXIvYXdzEIL//////////wEaDMyExampleSessionToken'
    ... )

The session token will be included in the ``X-Amz-Security-Token`` header
for header-based auth, or as a query parameter for query string auth.


Presigned URLs (Query String Authentication)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

To generate presigned URLs with the signature in the query string, set
``include_in_query=True``::

    >>> auth = AWS4Auth(
    ...     access_key='AKIAIOSFODNN7EXAMPLE',
    ...     secret_key='wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY',
    ...     region='us-east-1',
    ...     service='s3',
    ...     include_in_query=True,
    ...     expires=86400  # 24 hours
    ... )
    >>> req = requests.Request(
    ...     'GET',
    ...     'https://examplebucket.s3.amazonaws.com/test.txt',
    ...     auth=auth
    ... )
    >>> prepared = req.prepare()
    >>> print(prepared.url)
    https://examplebucket.s3.amazonaws.com/test.txt?X-Amz-Algorithm=AWS4-HMAC-SHA256&...

The resulting URL contains all authentication information in the query string
and can be shared with others to grant temporary access to your AWS resources.


Service-Specific Behavior
~~~~~~~~~~~~~~~~~~~~~~~~~

The :class:`AWS4Auth <requests.auth.AWS4Auth>` class handles some service-specific
behaviors automatically:

- **Amazon S3**: Paths are not normalized (double slashes are preserved), and
  forward slashes in object key names are not URI-encoded.
- **Other services**: Paths are normalized (``.`` and ``..`` are resolved,
  redundant slashes are removed).


Examples
~~~~~~~~

**Uploading to S3 with header auth**::

    >>> auth = AWS4Auth(
    ...     access_key='AKIAIOSFODNN7EXAMPLE',
    ...     secret_key='wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY',
    ...     region='us-east-1',
    ...     service='s3'
    ... )
    >>> response = requests.put(
    ...     'https://examplebucket.s3.amazonaws.com/newfile.txt',
    ...     data='Hello, World!',
    ...     auth=auth
    ... )

**Listing objects with query parameters**::

    >>> auth = AWS4Auth(
    ...     access_key='AKIAIOSFODNN7EXAMPLE',
    ...     secret_key='wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY',
    ...     region='us-east-1',
    ...     service='s3'
    ... )
    >>> response = requests.get(
    ...     'https://examplebucket.s3.amazonaws.com/',
    ...     params={'max-keys': 10, 'prefix': 'photos/'},
    ...     auth=auth
    ... )

**Using with a Session**::

    >>> session = requests.Session()
    >>> session.auth = AWS4Auth(
    ...     access_key='AKIAIOSFODNN7EXAMPLE',
    ...     secret_key='wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY',
    ...     region='us-east-1',
    ...     service='ec2'
    ... )
    >>> response = session.get(
    ...     'https://ec2.us-east-1.amazonaws.com/',
    ...     params={'Action': 'DescribeInstances', 'Version': '2016-11-15'}
    ... )


OAuth 1 Authentication
----------------------

A common form of authentication for several web APIs is OAuth. The ``requests-oauthlib``
library allows Requests users to easily make OAuth 1 authenticated requests::

    >>> import requests
    >>> from requests_oauthlib import OAuth1

    >>> url = 'https://api.twitter.com/1.1/account/verify_credentials.json'
    >>> auth = OAuth1('YOUR_APP_KEY', 'YOUR_APP_SECRET',
    ...               'USER_OAUTH_TOKEN', 'USER_OAUTH_TOKEN_SECRET')

    >>> requests.get(url, auth=auth)
    <Response [200]>

For more information on how to OAuth flow works, please see the official `OAuth`_ website.
For examples and documentation on requests-oauthlib, please see the `requests_oauthlib`_
repository on GitHub

OAuth 2 and OpenID Connect Authentication
-----------------------------------------

The ``requests-oauthlib`` library also handles OAuth 2, the authentication mechanism
underpinning OpenID Connect. See the `requests-oauthlib OAuth2 documentation`_ for
details of the various OAuth 2 credential management flows:

* `Web Application Flow`_
* `Mobile Application Flow`_
* `Legacy Application Flow`_
* `Backend Application Flow`_

Other Authentication
--------------------

Requests is designed to allow other forms of authentication to be easily and
quickly plugged in. Members of the open-source community frequently write
authentication handlers for more complicated or less commonly-used forms of
authentication. Some of the best have been brought together under the
`Requests organization`_, including:

- Kerberos_
- NTLM_

If you want to use any of these forms of authentication, go straight to their
GitHub page and follow the instructions.


New Forms of Authentication
---------------------------

If you can't find a good implementation of the form of authentication you
want, you can implement it yourself. Requests makes it easy to add your own
forms of authentication.

To do so, subclass :class:`AuthBase <requests.auth.AuthBase>` and implement the
``__call__()`` method::

    >>> import requests
    >>> class MyAuth(requests.auth.AuthBase):
    ...     def __call__(self, r):
    ...         # Implement my authentication
    ...         return r
    ...
    >>> url = 'https://httpbin.org/get'
    >>> requests.get(url, auth=MyAuth())
    <Response [200]>

When an authentication handler is attached to a request,
it is called during request setup. The ``__call__`` method must therefore do
whatever is required to make the authentication work. Some forms of
authentication will additionally add hooks to provide further functionality.

Further examples can be found under the `Requests organization`_ and in the
``auth.py`` file.

.. _OAuth: https://oauth.net/
.. _requests_oauthlib: https://github.com/requests/requests-oauthlib
.. _requests-oauthlib OAuth2 documentation: https://requests-oauthlib.readthedocs.io/en/latest/oauth2_workflow.html
.. _Web Application Flow: https://requests-oauthlib.readthedocs.io/en/latest/oauth2_workflow.html#web-application-flow
.. _Mobile Application Flow: https://requests-oauthlib.readthedocs.io/en/latest/oauth2_workflow.html#mobile-application-flow
.. _Legacy Application Flow: https://requests-oauthlib.readthedocs.io/en/latest/oauth2_workflow.html#legacy-application-flow
.. _Backend Application Flow: https://requests-oauthlib.readthedocs.io/en/latest/oauth2_workflow.html#backend-application-flow
.. _Kerberos: https://github.com/requests/requests-kerberos
.. _NTLM: https://github.com/requests/requests-ntlm
.. _Requests organization: https://github.com/requests
