"""Tests for AWS Signature Version 4 authentication."""

import hashlib
import hmac
import pytest
from datetime import datetime, timezone

from requests import Request
from requests.auth import AWS4Auth


class TestAWS4AuthBasic:
    """Basic tests for AWS4Auth class."""
    
    def test_init(self):
        """Test basic initialization."""
        auth = AWS4Auth(
            access_key='AKIAIOSFODNN7EXAMPLE',
            secret_key='wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY',
            region='us-east-1',
            service='s3'
        )
        
        assert auth.access_key == 'AKIAIOSFODNN7EXAMPLE'
        assert auth.secret_key == 'wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY'
        assert auth.region == 'us-east-1'
        assert auth.service == 's3'
        assert auth.session_token is None
        assert auth.include_in_query is False
        assert auth.expires == 3600
    
    def test_init_with_session_token(self):
        """Test initialization with session token."""
        auth = AWS4Auth(
            access_key='AKIAIOSFODNN7EXAMPLE',
            secret_key='wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY',
            region='us-east-1',
            service='s3',
            session_token='FwoGZXIvYXdzEIL//////////wEaDMy'
        )
        
        assert auth.session_token == 'FwoGZXIvYXdzEIL//////////wEaDMy'
    
    def test_init_with_query_mode(self):
        """Test initialization with query string mode."""
        auth = AWS4Auth(
            access_key='AKIAIOSFODNN7EXAMPLE',
            secret_key='wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY',
            region='us-east-1',
            service='s3',
            include_in_query=True,
            expires=86400
        )
        
        assert auth.include_in_query is True
        assert auth.expires == 86400
    
    def test_init_invalid_expires(self):
        """Test initialization with invalid expires value."""
        with pytest.raises(ValueError):
            AWS4Auth(
                access_key='AKIAIOSFODNN7EXAMPLE',
                secret_key='wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY',
                region='us-east-1',
                service='s3',
                expires=0
            )
        
        with pytest.raises(ValueError):
            AWS4Auth(
                access_key='AKIAIOSFODNN7EXAMPLE',
                secret_key='wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY',
                region='us-east-1',
                service='s3',
                expires=604801
            )
    
    def test_eq(self):
        """Test equality comparison."""
        auth1 = AWS4Auth(
            access_key='key1',
            secret_key='secret1',
            region='us-east-1',
            service='s3'
        )
        
        auth2 = AWS4Auth(
            access_key='key1',
            secret_key='secret1',
            region='us-east-1',
            service='s3'
        )
        
        auth3 = AWS4Auth(
            access_key='key2',
            secret_key='secret1',
            region='us-east-1',
            service='s3'
        )
        
        assert auth1 == auth2
        assert auth1 != auth3


class TestAWS4AuthSignature:
    """Tests for AWS4Auth signature calculations."""
    
    TEST_CREDENTIALS = {
        'access_key': 'AKIAIOSFODNN7EXAMPLE',
        'secret_key': 'wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY',
    }
    
    def _sign(self, key, msg):
        """Sign a message with a key using HMAC-SHA256."""
        return hmac.new(key, msg.encode('utf-8'), hashlib.sha256).digest()
    
    def test_get_signature_key(self):
        """Test signing key derivation."""
        auth = AWS4Auth(
            access_key=self.TEST_CREDENTIALS['access_key'],
            secret_key=self.TEST_CREDENTIALS['secret_key'],
            region='us-east-1',
            service='s3'
        )
        
        date_stamp = '20130524'
        signing_key = auth._get_signature_key(date_stamp)
        
        expected_key = self._sign(
            self._sign(
                self._sign(
                    self._sign(
                        ('AWS4' + self.TEST_CREDENTIALS['secret_key']).encode('utf-8'),
                        date_stamp
                    ),
                    'us-east-1'
                ),
                's3'
            ),
            'aws4_request'
        )
        
        assert signing_key == expected_key
    
    def test_uri_encode(self):
        """Test URI encoding."""
        auth = AWS4Auth(
            access_key='key',
            secret_key='secret',
            region='us-east-1',
            service='s3'
        )
        
        assert auth._uri_encode('test.txt') == 'test.txt'
        assert auth._uri_encode('test file.txt') == 'test%20file.txt'
        assert auth._uri_encode('test$file.txt') == 'test%24file.txt'
        
        assert auth._uri_encode('/') == '%2F'
        
        assert auth._uri_encode('a') == 'a'
        assert auth._uri_encode('-') == '-'
        assert auth._uri_encode('.') == '.'
        assert auth._uri_encode('_') == '_'
        assert auth._uri_encode('~') == '~'
        
        assert auth._uri_encode(' ') == '%20'
        
        assert auth._uri_encode('$') == '%24'
        assert auth._uri_encode('&') == '%26'
        assert auth._uri_encode('=') == '%3D'
        assert auth._uri_encode(':') == '%3A'
        assert auth._uri_encode(';') == '%3B'
        assert auth._uri_encode('+') == '%2B'
        assert auth._uri_encode(',') == '%2C'
        assert auth._uri_encode('?') == '%3F'
        assert auth._uri_encode('@') == '%40'
        
        assert auth._uri_encode('中国') == '%E4%B8%AD%E5%9B%BD'
    
    def test_uri_decode(self):
        """Test URI decoding."""
        auth = AWS4Auth(
            access_key='key',
            secret_key='secret',
            region='us-east-1',
            service='s3'
        )
        
        assert auth._uri_decode('test.txt') == 'test.txt'
        assert auth._uri_decode('test%20file.txt') == 'test file.txt'
        assert auth._uri_decode('test%24file.txt') == 'test$file.txt'
        assert auth._uri_decode('%2F') == '/'
        
        assert auth._uri_decode('a%2Fb') == 'a/b'
        assert auth._uri_decode('') == ''
    
    def test_build_canonical_uri_s3(self):
        """Test canonical URI building for S3."""
        auth = AWS4Auth(
            access_key='key',
            secret_key='secret',
            region='us-east-1',
            service='s3'
        )
        
        assert auth._build_canonical_uri('') == '/'
        assert auth._build_canonical_uri('/') == '/'
        
        assert auth._build_canonical_uri('/test.txt') == '/test.txt'
        
        assert auth._build_canonical_uri('/photos/Jan/sample.jpg') == '/photos/Jan/sample.jpg'
        
        assert auth._build_canonical_uri('/test%24file.txt') == '/test%24file.txt'
        
        assert auth._build_canonical_uri('/test file.txt') == '/test%20file.txt'
        
        assert auth._build_canonical_uri('/test//path/../file') == '/test//path/../file'
    
    def test_build_canonical_uri_other(self):
        """Test canonical URI building for non-S3 services."""
        auth = AWS4Auth(
            access_key='key',
            secret_key='secret',
            region='us-east-1',
            service='ec2'
        )
        
        assert auth._build_canonical_uri('') == '/'
        assert auth._build_canonical_uri('/') == '/'
        
        assert auth._build_canonical_uri('/test/./path/../file') == '/test/file'
        
        assert auth._build_canonical_uri('/test//path/') == '/test/path/'
        
        assert auth._build_canonical_uri('/test%24file.txt') == '/test%24file.txt'
        
        assert auth._build_canonical_uri('/api/v1/../v2/users') == '/api/v2/users'


class TestAWS4AuthIntegration:
    """Integration tests for AWS4Auth."""
    
    TEST_CREDENTIALS = {
        'access_key': 'AKIAIOSFODNN7EXAMPLE',
        'secret_key': 'wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY',
    }
    
    def test_header_based_auth(self):
        """Test header-based authentication."""
        auth = AWS4Auth(
            access_key=self.TEST_CREDENTIALS['access_key'],
            secret_key=self.TEST_CREDENTIALS['secret_key'],
            region='us-east-1',
            service='s3'
        )
        
        req = Request(
            'GET',
            'https://examplebucket.s3.amazonaws.com/test.txt',
            headers={
                'x-amz-date': '20130524T000000Z'
            }
        )
        
        prepared = req.prepare()
        signed = auth(prepared)
        
        assert 'Authorization' in signed.headers
        assert signed.headers['Authorization'].startswith('AWS4-HMAC-SHA256 ')
        assert 'Credential=AKIAIOSFODNN7EXAMPLE/20130524/us-east-1/s3/aws4_request' in signed.headers['Authorization']
        assert 'SignedHeaders=' in signed.headers['Authorization']
        assert 'Signature=' in signed.headers['Authorization']
        
        assert 'x-amz-date' in signed.headers
        assert 'x-amz-content-sha256' in signed.headers
    
    def test_query_based_auth(self):
        """Test query string authentication (presigned URL)."""
        auth = AWS4Auth(
            access_key=self.TEST_CREDENTIALS['access_key'],
            secret_key=self.TEST_CREDENTIALS['secret_key'],
            region='us-east-1',
            service='s3',
            include_in_query=True,
            expires=86400
        )
        
        req = Request(
            'GET',
            'https://examplebucket.s3.amazonaws.com/test.txt'
        )
        
        prepared = req.prepare()
        
        original_url = prepared.url
        signed = auth(prepared)
        
        assert signed.url != original_url
        assert 'X-Amz-Algorithm=AWS4-HMAC-SHA256' in signed.url
        assert 'X-Amz-Credential=' in signed.url
        assert 'X-Amz-Date=' in signed.url
        assert 'X-Amz-Expires=86400' in signed.url
        assert 'X-Amz-SignedHeaders=' in signed.url
        assert 'X-Amz-Signature=' in signed.url
    
    def test_session_token_in_header_auth(self):
        """Test session token support in header auth."""
        session_token = 'FwoGZXIvYXdzEIL//////////wEaDMyExampleSessionToken'
        
        auth = AWS4Auth(
            access_key=self.TEST_CREDENTIALS['access_key'],
            secret_key=self.TEST_CREDENTIALS['secret_key'],
            region='us-east-1',
            service='s3',
            session_token=session_token
        )
        
        req = Request(
            'GET',
            'https://examplebucket.s3.amazonaws.com/test.txt',
            headers={
                'x-amz-date': '20130524T000000Z'
            }
        )
        
        prepared = req.prepare()
        signed = auth(prepared)
        
        assert 'x-amz-security-token' in signed.headers
        assert signed.headers['x-amz-security-token'] == session_token
        
        assert 'Authorization' in signed.headers
        assert 'signedheaders' in signed.headers['Authorization'].lower()
    
    def test_session_token_in_query_auth(self):
        """Test session token support in query auth."""
        session_token = 'FwoGZXIvYXdzEIL//////////wEaDMyExampleSessionToken'
        
        auth = AWS4Auth(
            access_key=self.TEST_CREDENTIALS['access_key'],
            secret_key=self.TEST_CREDENTIALS['secret_key'],
            region='us-east-1',
            service='s3',
            session_token=session_token,
            include_in_query=True,
            expires=3600
        )
        
        req = Request(
            'GET',
            'https://examplebucket.s3.amazonaws.com/test.txt'
        )
        
        prepared = req.prepare()
        signed = auth(prepared)
        
        assert 'X-Amz-Security-Token=' in signed.url
    
    def test_with_query_params(self):
        """Test signing with existing query parameters."""
        auth = AWS4Auth(
            access_key=self.TEST_CREDENTIALS['access_key'],
            secret_key=self.TEST_CREDENTIALS['secret_key'],
            region='us-east-1',
            service='s3'
        )
        
        req = Request(
            'GET',
            'https://examplebucket.s3.amazonaws.com/?max-keys=2&prefix=J',
            headers={
                'x-amz-date': '20130524T000000Z'
            }
        )
        
        prepared = req.prepare()
        signed = auth(prepared)
        
        assert 'Authorization' in signed.headers
        assert 'max-keys=2' in signed.url
        assert 'prefix=J' in signed.url
    
    def test_put_request(self):
        """Test signing PUT requests."""
        auth = AWS4Auth(
            access_key=self.TEST_CREDENTIALS['access_key'],
            secret_key=self.TEST_CREDENTIALS['secret_key'],
            region='us-east-1',
            service='s3'
        )
        
        req = Request(
            'PUT',
            'https://examplebucket.s3.amazonaws.com/test%24file.text',
            data='Welcome to Amazon S3.',
            headers={
                'x-amz-date': '20130524T000000Z',
                'x-amz-storage-class': 'REDUCED_REDUNDANCY'
            }
        )
        
        prepared = req.prepare()
        signed = auth(prepared)
        
        assert 'Authorization' in signed.headers
        assert 'x-amz-storage-class' in signed.headers
        assert 'x-amz-content-sha256' in signed.headers
    
    def test_with_custom_headers(self):
        """Test signing with custom headers that should be included."""
        auth = AWS4Auth(
            access_key=self.TEST_CREDENTIALS['access_key'],
            secret_key=self.TEST_CREDENTIALS['secret_key'],
            region='us-east-1',
            service='s3'
        )
        
        req = Request(
            'GET',
            'https://examplebucket.s3.amazonaws.com/test.txt',
            headers={
                'x-amz-date': '20130524T000000Z',
                'content-type': 'text/plain',
                'range': 'bytes=0-9'
            }
        )
        
        prepared = req.prepare()
        signed = auth(prepared)
        
        assert 'Authorization' in signed.headers
        auth_header = signed.headers['Authorization']
        assert 'content-type' in auth_header.lower()
        assert 'range' in auth_header.lower()


class TestAWS4AuthTestVectors:
    """Tests using AWS SigV4 official test vectors from AWS documentation.
    
    These tests use exact values from:
    https://docs.aws.amazon.com/AmazonS3/latest/API/sig-v4-header-based-auth.html
    """
    
    TEST_CREDENTIALS = {
        'access_key': 'AKIAIOSFODNN7EXAMPLE',
        'secret_key': 'wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY',
    }
    
    REGION = 'us-east-1'
    SERVICE = 's3'
    DATESTAMP = '20130524'
    AMZDATE = '20130524T000000Z'
    
    EMPTY_BODY_HASH = 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'
    
    def _sign(self, key, msg):
        return hmac.new(key, msg.encode('utf-8'), hashlib.sha256).digest()
    
    def test_get_object_exact_canonical_request(self):
        """Test GET Object example from AWS docs - exact canonical request.
        
        Example: GET /test.txt with Range: bytes=0-9
        
        Expected CanonicalRequest:
        GET
        /test.txt
        
        host:examplebucket.s3.amazonaws.com
        range:bytes=0-9
        x-amz-content-sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855
        x-amz-date:20130524T000000Z
        
        host;range;x-amz-content-sha256;x-amz-date
        e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855
        """
        auth = AWS4Auth(
            access_key=self.TEST_CREDENTIALS['access_key'],
            secret_key=self.TEST_CREDENTIALS['secret_key'],
            region=self.REGION,
            service=self.SERVICE
        )
        
        req = Request(
            'GET',
            'https://examplebucket.s3.amazonaws.com/test.txt',
            headers={
                'host': 'examplebucket.s3.amazonaws.com',
                'range': 'bytes=0-9',
                'x-amz-content-sha256': self.EMPTY_BODY_HASH,
                'x-amz-date': self.AMZDATE
            }
        )
        
        prepared = req.prepare()
        
        canonical_request, _, _, _ = auth._build_canonical_request(
            prepared, self.AMZDATE, self.DATESTAMP
        )
        
        lines = canonical_request.split('\n')
        assert len(lines) == 10
        
        assert lines[0] == 'GET'
        assert lines[1] == '/test.txt'
        assert lines[2] == ''
        
        assert lines[3] == 'host:examplebucket.s3.amazonaws.com'
        assert lines[4] == 'range:bytes=0-9'
        assert lines[5] == f'x-amz-content-sha256:{self.EMPTY_BODY_HASH}'
        assert lines[6] == f'x-amz-date:{self.AMZDATE}'
        
        assert lines[7] == ''
        assert lines[8] == 'host;range;x-amz-content-sha256;x-amz-date'
        assert lines[9] == self.EMPTY_BODY_HASH
    
    def test_get_object_exact_string_to_sign(self):
        """Test GET Object example - exact string to sign.
        
        Expected StringToSign:
        AWS4-HMAC-SHA256
        20130524T000000Z
        20130524/us-east-1/s3/aws4_request
        7344ae5b7ee6c3e7e6b0fe0640412a37625d1fbfff95c48bbb2dc43964946972
        """
        auth = AWS4Auth(
            access_key=self.TEST_CREDENTIALS['access_key'],
            secret_key=self.TEST_CREDENTIALS['secret_key'],
            region=self.REGION,
            service=self.SERVICE
        )
        
        req = Request(
            'GET',
            'https://examplebucket.s3.amazonaws.com/test.txt',
            headers={
                'host': 'examplebucket.s3.amazonaws.com',
                'range': 'bytes=0-9',
                'x-amz-content-sha256': self.EMPTY_BODY_HASH,
                'x-amz-date': self.AMZDATE
            }
        )
        
        prepared = req.prepare()
        
        canonical_request, _, _, _ = auth._build_canonical_request(
            prepared, self.AMZDATE, self.DATESTAMP
        )
        
        string_to_sign, _ = auth._build_string_to_sign(
            canonical_request, self.AMZDATE, self.DATESTAMP
        )
        
        expected_canonical_hash = '7344ae5b7ee6c3e7e6b0fe0640412a37625d1fbfff95c48bbb2dc43964946972'
        
        lines = string_to_sign.split('\n')
        assert len(lines) == 4
        
        assert lines[0] == 'AWS4-HMAC-SHA256'
        assert lines[1] == self.AMZDATE
        assert lines[2] == f'{self.DATESTAMP}/{self.REGION}/{self.SERVICE}/aws4_request'
        assert lines[3] == expected_canonical_hash
    
    def test_get_object_exact_signature(self):
        """Test GET Object example - exact signature.
        
        Expected Signature:
        f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41
        """
        auth = AWS4Auth(
            access_key=self.TEST_CREDENTIALS['access_key'],
            secret_key=self.TEST_CREDENTIALS['secret_key'],
            region=self.REGION,
            service=self.SERVICE
        )
        
        req = Request(
            'GET',
            'https://examplebucket.s3.amazonaws.com/test.txt',
            headers={
                'host': 'examplebucket.s3.amazonaws.com',
                'range': 'bytes=0-9',
                'x-amz-content-sha256': self.EMPTY_BODY_HASH,
                'x-amz-date': self.AMZDATE
            }
        )
        
        prepared = req.prepare()
        
        canonical_request, _, _, _ = auth._build_canonical_request(
            prepared, self.AMZDATE, self.DATESTAMP
        )
        
        string_to_sign, _ = auth._build_string_to_sign(
            canonical_request, self.AMZDATE, self.DATESTAMP
        )
        
        signing_key = auth._get_signature_key(self.DATESTAMP)
        signature = self._sign(signing_key, string_to_sign).hex().lower()
        
        expected_signature = 'f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41'
        
        assert signature == expected_signature
    
    def test_get_bucket_lifecycle_exact_canonical_request(self):
        """Test GET Bucket Lifecycle example - exact canonical request.
        
        Expected CanonicalRequest:
        GET
        /
        lifecycle=
        host:examplebucket.s3.amazonaws.com
        x-amz-content-sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855
        x-amz-date:20130524T000000Z
        
        host;x-amz-content-sha256;x-amz-date
        e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855
        """
        auth = AWS4Auth(
            access_key=self.TEST_CREDENTIALS['access_key'],
            secret_key=self.TEST_CREDENTIALS['secret_key'],
            region=self.REGION,
            service=self.SERVICE
        )
        
        req = Request(
            'GET',
            'https://examplebucket.s3.amazonaws.com/?lifecycle',
            headers={
                'host': 'examplebucket.s3.amazonaws.com',
                'x-amz-content-sha256': self.EMPTY_BODY_HASH,
                'x-amz-date': self.AMZDATE
            }
        )
        
        prepared = req.prepare()
        
        canonical_request, _, _, _ = auth._build_canonical_request(
            prepared, self.AMZDATE, self.DATESTAMP
        )
        
        lines = canonical_request.split('\n')
        assert len(lines) == 9
        
        assert lines[0] == 'GET'
        assert lines[1] == '/'
        assert lines[2] == 'lifecycle='
        assert lines[3] == 'host:examplebucket.s3.amazonaws.com'
        assert lines[4] == f'x-amz-content-sha256:{self.EMPTY_BODY_HASH}'
        assert lines[5] == f'x-amz-date:{self.AMZDATE}'
        assert lines[6] == ''
        assert lines[7] == 'host;x-amz-content-sha256;x-amz-date'
        assert lines[8] == self.EMPTY_BODY_HASH
    
    def test_get_bucket_lifecycle_exact_signature(self):
        """Test GET Bucket Lifecycle example - exact signature.
        
        Expected StringToSign hash: 9766c798316ff2757b517bc739a67f6213b4ab36dd5da2f94eaebf79c77395ca
        Expected Signature: fea454ca298b7da1c68078a5d1bdbfbbe0d65c699e0f91ac7a200a0136783543
        """
        auth = AWS4Auth(
            access_key=self.TEST_CREDENTIALS['access_key'],
            secret_key=self.TEST_CREDENTIALS['secret_key'],
            region=self.REGION,
            service=self.SERVICE
        )
        
        req = Request(
            'GET',
            'https://examplebucket.s3.amazonaws.com/?lifecycle',
            headers={
                'host': 'examplebucket.s3.amazonaws.com',
                'x-amz-content-sha256': self.EMPTY_BODY_HASH,
                'x-amz-date': self.AMZDATE
            }
        )
        
        prepared = req.prepare()
        
        canonical_request, _, _, _ = auth._build_canonical_request(
            prepared, self.AMZDATE, self.DATESTAMP
        )
        
        string_to_sign, _ = auth._build_string_to_sign(
            canonical_request, self.AMZDATE, self.DATESTAMP
        )
        
        expected_canonical_hash = '9766c798316ff2757b517bc739a67f6213b4ab36dd5da2f94eaebf79c77395ca'
        
        lines = string_to_sign.split('\n')
        assert lines[3] == expected_canonical_hash
        
        signing_key = auth._get_signature_key(self.DATESTAMP)
        signature = self._sign(signing_key, string_to_sign).hex().lower()
        
        expected_signature = 'fea454ca298b7da1c68078a5d1bdbfbbe0d65c699e0f91ac7a200a0136783543'
        
        assert signature == expected_signature
    
    def test_list_objects_exact_canonical_request(self):
        """Test List Objects (GET Bucket) example - exact canonical request.
        
        Query: ?max-keys=2&prefix=J
        
        Expected CanonicalRequest:
        GET
        /
        max-keys=2&prefix=J
        host:examplebucket.s3.amazonaws.com
        x-amz-content-sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855
        x-amz-date:20130524T000000Z
        
        host;x-amz-content-sha256;x-amz-date
        e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855
        """
        auth = AWS4Auth(
            access_key=self.TEST_CREDENTIALS['access_key'],
            secret_key=self.TEST_CREDENTIALS['secret_key'],
            region=self.REGION,
            service=self.SERVICE
        )
        
        req = Request(
            'GET',
            'https://examplebucket.s3.amazonaws.com/?max-keys=2&prefix=J',
            headers={
                'host': 'examplebucket.s3.amazonaws.com',
                'x-amz-content-sha256': self.EMPTY_BODY_HASH,
                'x-amz-date': self.AMZDATE
            }
        )
        
        prepared = req.prepare()
        
        canonical_request, _, _, _ = auth._build_canonical_request(
            prepared, self.AMZDATE, self.DATESTAMP
        )
        
        lines = canonical_request.split('\n')
        assert len(lines) == 9
        
        assert lines[0] == 'GET'
        assert lines[1] == '/'
        assert lines[2] == 'max-keys=2&prefix=J'
        assert lines[3] == 'host:examplebucket.s3.amazonaws.com'
        assert lines[4] == f'x-amz-content-sha256:{self.EMPTY_BODY_HASH}'
        assert lines[5] == f'x-amz-date:{self.AMZDATE}'
        assert lines[6] == ''
        assert lines[7] == 'host;x-amz-content-sha256;x-amz-date'
        assert lines[8] == self.EMPTY_BODY_HASH
    
    def test_list_objects_exact_signature(self):
        """Test List Objects example - exact signature.
        
        Expected StringToSign hash: df57d21db20da04d7fa30298dd4488ba3a2b47ca3a489c74750e0f1e7df1b9b7
        Expected Signature: 34b48302e7b5fa45bde8084f4b7868a86f0a534bc59db6670ed5711ef69dc6f7
        """
        auth = AWS4Auth(
            access_key=self.TEST_CREDENTIALS['access_key'],
            secret_key=self.TEST_CREDENTIALS['secret_key'],
            region=self.REGION,
            service=self.SERVICE
        )
        
        req = Request(
            'GET',
            'https://examplebucket.s3.amazonaws.com/?max-keys=2&prefix=J',
            headers={
                'host': 'examplebucket.s3.amazonaws.com',
                'x-amz-content-sha256': self.EMPTY_BODY_HASH,
                'x-amz-date': self.AMZDATE
            }
        )
        
        prepared = req.prepare()
        
        canonical_request, _, _, _ = auth._build_canonical_request(
            prepared, self.AMZDATE, self.DATESTAMP
        )
        
        string_to_sign, _ = auth._build_string_to_sign(
            canonical_request, self.AMZDATE, self.DATESTAMP
        )
        
        expected_canonical_hash = 'df57d21db20da04d7fa30298dd4488ba3a2b47ca3a489c74750e0f1e7df1b9b7'
        
        lines = string_to_sign.split('\n')
        assert lines[3] == expected_canonical_hash
        
        signing_key = auth._get_signature_key(self.DATESTAMP)
        signature = self._sign(signing_key, string_to_sign).hex().lower()
        
        expected_signature = '34b48302e7b5fa45bde8084f4b7868a86f0a534bc59db6670ed5711ef69dc6f7'
        
        assert signature == expected_signature
    
    def test_query_string_sorting_by_encoded_key(self):
        """Test that query string is sorted by encoded key, not raw key.
        
        AWS SigV4 spec says: "You must also sort the parameters in the canonical 
        query string alphabetically by key name. The sorting occurs after encoding."
        
        For example: 'a+b' vs 'a b' when encoded:
        - 'a+b' encodes to 'a%2Bb'
        - 'a b' encodes to 'a%20b'
        Sorted order should be: 'a%20b' < 'a%2Bb'
        """
        auth = AWS4Auth(
            access_key=self.TEST_CREDENTIALS['access_key'],
            secret_key=self.TEST_CREDENTIALS['secret_key'],
            region=self.REGION,
            service=self.SERVICE
        )
        
        req = Request(
            'GET',
            'https://examplebucket.s3.amazonaws.com/?a+b=1&a b=2',
            headers={
                'host': 'examplebucket.s3.amazonaws.com',
                'x-amz-content-sha256': self.EMPTY_BODY_HASH,
                'x-amz-date': self.AMZDATE
            }
        )
        
        prepared = req.prepare()
        
        canonical_request, _, _, _ = auth._build_canonical_request(
            prepared, self.AMZDATE, self.DATESTAMP
        )
        
        lines = canonical_request.split('\n')
        query_string = lines[2]
        
        assert 'a%20b=2' in query_string
        assert 'a%2Bb=1' in query_string
        
        parts = query_string.split('&')
        assert parts[0] == 'a%20b=2'
        assert parts[1] == 'a%2Bb=1'
    
    def test_duplicate_query_keys(self):
        """Test handling of duplicate query keys.
        
        AWS SigV4 requires preserving duplicate keys and sorting them properly.
        """
        auth = AWS4Auth(
            access_key=self.TEST_CREDENTIALS['access_key'],
            secret_key=self.TEST_CREDENTIALS['secret_key'],
            region=self.REGION,
            service=self.SERVICE
        )
        
        req = Request(
            'GET',
            'https://examplebucket.s3.amazonaws.com/?tag=a&tag=b',
            headers={
                'host': 'examplebucket.s3.amazonaws.com',
                'x-amz-content-sha256': self.EMPTY_BODY_HASH,
                'x-amz-date': self.AMZDATE
            }
        )
        
        prepared = req.prepare()
        
        canonical_request, _, _, _ = auth._build_canonical_request(
            prepared, self.AMZDATE, self.DATESTAMP
        )
        
        lines = canonical_request.split('\n')
        query_string = lines[2]
        
        assert query_string == 'tag=a&tag=b'


class TestAWS4AuthEdgeCases:
    """Edge case tests for AWS4Auth."""
    
    def test_empty_body_hash(self):
        """Test that empty body has correct hash."""
        auth = AWS4Auth(
            access_key='key',
            secret_key='secret',
            region='us-east-1',
            service='s3'
        )
        
        req = Request('GET', 'https://examplebucket.s3.amazonaws.com/test.txt')
        prepared = req.prepare()
        prepared.body = b''
        
        payload_hash = auth._get_payload_hash(prepared)
        expected_empty_hash = hashlib.sha256(b'').hexdigest().lower()
        
        assert payload_hash == expected_empty_hash
    
    def test_none_body_hash(self):
        """Test that None body has correct hash."""
        auth = AWS4Auth(
            access_key='key',
            secret_key='secret',
            region='us-east-1',
            service='s3'
        )
        
        req = Request('GET', 'https://examplebucket.s3.amazonaws.com/test.txt')
        prepared = req.prepare()
        prepared.body = None
        
        payload_hash = auth._get_payload_hash(prepared)
        expected_empty_hash = hashlib.sha256(b'').hexdigest().lower()
        
        assert payload_hash == expected_empty_hash
    
    def test_string_body_hash(self):
        """Test that string body is properly handled."""
        auth = AWS4Auth(
            access_key='key',
            secret_key='secret',
            region='us-east-1',
            service='s3'
        )
        
        req = Request('PUT', 'https://examplebucket.s3.amazonaws.com/test.txt', data='test content')
        prepared = req.prepare()
        
        payload_hash = auth._get_payload_hash(prepared)
        expected_hash = hashlib.sha256(b'test content').hexdigest().lower()
        
        assert payload_hash == expected_hash
    
    def test_date_from_x_amz_date_header(self):
        """Test that date is extracted from x-amz-date header."""
        auth = AWS4Auth(
            access_key='key',
            secret_key='secret',
            region='us-east-1',
            service='s3'
        )
        
        req = Request(
            'GET',
            'https://examplebucket.s3.amazonaws.com/test.txt',
            headers={'x-amz-date': '20230101T120000Z'}
        )
        prepared = req.prepare()
        
        amzdate, datestamp = auth._get_timestamp_from_headers(prepared)
        
        assert amzdate == '20230101T120000Z'
        assert datestamp == '20230101'
    
    def test_host_with_port(self):
        """Test host extraction with non-default port."""
        auth = AWS4Auth(
            access_key='key',
            secret_key='secret',
            region='us-east-1',
            service='s3'
        )
        
        from urllib.parse import urlsplit
        
        parsed = urlsplit('https://examplebucket.s3.amazonaws.com:8443/test.txt')
        host = auth._get_host(parsed)
        
        assert host == 'examplebucket.s3.amazonaws.com:8443'
    
    def test_host_with_default_port(self):
        """Test host extraction with default port (should not include port)."""
        auth = AWS4Auth(
            access_key='key',
            secret_key='secret',
            region='us-east-1',
            service='s3'
        )
        
        from urllib.parse import urlsplit
        
        parsed = urlsplit('https://examplebucket.s3.amazonaws.com:443/test.txt')
        host = auth._get_host(parsed)
        
        assert host == 'examplebucket.s3.amazonaws.com'
