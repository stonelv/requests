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
        
        assert auth._uri_encode('/path/to/file', encode_slash=True) == '%2Fpath%2Fto%2Ffile'
        assert auth._uri_encode('/path/to/file', encode_slash=False) == '/path/to/file'
    
    def test_normalize_path_s3(self):
        """Test path normalization for S3."""
        auth = AWS4Auth(
            access_key='key',
            secret_key='secret',
            region='us-east-1',
            service='s3'
        )
        
        assert auth._normalize_path('/test//path/../file') == '/test//path/../file'
        assert auth._normalize_path('') == '/'
        assert auth._normalize_path('/photos/Jan/sample.jpg') == '/photos/Jan/sample.jpg'
    
    def test_normalize_path_other(self):
        """Test path normalization for non-S3 services."""
        auth = AWS4Auth(
            access_key='key',
            secret_key='secret',
            region='us-east-1',
            service='ec2'
        )
        
        assert auth._normalize_path('/test/./path/../file') == '/test/file'
        assert auth._normalize_path('/test//path/') == '/test/path/'
        assert auth._normalize_path('') == '/'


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
    """Tests using AWS SigV4 test vectors."""
    
    TEST_CREDENTIALS = {
        'access_key': 'AKIAIOSFODNN7EXAMPLE',
        'secret_key': 'wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY',
    }
    
    def _sign(self, key, msg):
        return hmac.new(key, msg.encode('utf-8'), hashlib.sha256).digest()
    
    def test_canonical_request_get_object(self):
        """Test canonical request for GET Object example from AWS docs.
        
        Example: GET /test.txt with Range header
        """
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
                'host': 'examplebucket.s3.amazonaws.com',
                'range': 'bytes=0-9',
                'x-amz-content-sha256': 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
                'x-amz-date': '20130524T000000Z'
            }
        )
        
        prepared = req.prepare()
        
        canonical_request, _, _, _ = auth._build_canonical_request(
            prepared, '20130524T000000Z', '20130524'
        )
        
        lines = canonical_request.split('\n')
        assert lines[0] == 'GET'
        assert lines[1] == '/test.txt'
        assert lines[2] == ''
        
        assert 'host:examplebucket.s3.amazonaws.com' in canonical_request
        assert 'range:bytes=0-9' in canonical_request
        assert 'x-amz-content-sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855' in canonical_request
        assert 'x-amz-date:20130524T000000Z' in canonical_request
    
    def test_get_bucket_lifecycle(self):
        """Test GET Bucket Lifecycle example from AWS docs."""
        auth = AWS4Auth(
            access_key=self.TEST_CREDENTIALS['access_key'],
            secret_key=self.TEST_CREDENTIALS['secret_key'],
            region='us-east-1',
            service='s3'
        )
        
        req = Request(
            'GET',
            'https://examplebucket.s3.amazonaws.com/?lifecycle',
            headers={
                'host': 'examplebucket.s3.amazonaws.com',
                'x-amz-content-sha256': 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
                'x-amz-date': '20130524T000000Z'
            }
        )
        
        prepared = req.prepare()
        
        canonical_request, _, _, _ = auth._build_canonical_request(
            prepared, '20130524T000000Z', '20130524'
        )
        
        lines = canonical_request.split('\n')
        assert lines[0] == 'GET'
        assert lines[1] == '/'
        assert 'lifecycle=' in lines[2]
    
    def test_list_objects(self):
        """Test List Objects (GET Bucket) example from AWS docs."""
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
                'host': 'examplebucket.s3.amazonaws.com',
                'x-amz-content-sha256': 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
                'x-amz-date': '20130524T000000Z'
            }
        )
        
        prepared = req.prepare()
        
        canonical_request, _, _, _ = auth._build_canonical_request(
            prepared, '20130524T000000Z', '20130524'
        )
        
        lines = canonical_request.split('\n')
        assert lines[0] == 'GET'
        assert lines[1] == '/'
        
        query_parts = lines[2].split('&')
        assert len(query_parts) == 2
        assert 'max-keys=2' in query_parts
        assert 'prefix=J' in query_parts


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
        
        from urllib3.util import parse_url
        
        parsed = parse_url('https://examplebucket.s3.amazonaws.com:8443/test.txt')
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
        
        from urllib3.util import parse_url
        
        parsed = parse_url('https://examplebucket.s3.amazonaws.com:443/test.txt')
        host = auth._get_host(parsed)
        
        assert host == 'examplebucket.s3.amazonaws.com'
