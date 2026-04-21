"""Tests for the download API."""

import hashlib
import os
import tempfile
from unittest import mock

import pytest
from tests.testserver.server import Server

import requests
from requests.exceptions import (
    ContentLengthMismatchError,
    ETagMismatchError,
    ResumeNotSupportedError,
)


class TestDownload:
    def test_basic_download(self):
        """Test basic file download functionality."""
        content = b"Hello, this is a test file content for download."
        content_length = len(content)
        
        response = (
            "HTTP/1.1 200 OK\r\n"
            f"Content-Length: {content_length}\r\n"
            "\r\n"
        ).encode("utf-8") + content
        
        def handler(sock):
            sock.recv(1000)
            sock.sendall(response)
        
        with Server(handler) as (host, port):
            with tempfile.NamedTemporaryFile(delete=False) as tmp:
                tmp_path = tmp.name
            
            try:
                result = requests.download(
                    f"http://{host}:{port}",
                    tmp_path,
                    verify_checks=True,
                )
                
                assert result["url"] == f"http://{host}:{port}/"
                assert result["path"] == tmp_path
                assert result["size"] == content_length
                assert result["resumed"] is False
                assert result["content_length"] == content_length
                
                with open(tmp_path, "rb") as f:
                    assert f.read() == content
            finally:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
    
    def test_download_with_etag(self):
        """Test download with ETag verification."""
        content = b"Test content for ETag verification."
        md5_hash = hashlib.md5(content).hexdigest()
        content_length = len(content)
        
        response = (
            "HTTP/1.1 200 OK\r\n"
            f"Content-Length: {content_length}\r\n"
            f'ETag: "{md5_hash}"\r\n'
            "\r\n"
        ).encode("utf-8") + content
        
        def handler(sock):
            sock.recv(1000)
            sock.sendall(response)
        
        with Server(handler) as (host, port):
            with tempfile.NamedTemporaryFile(delete=False) as tmp:
                tmp_path = tmp.name
            
            try:
                result = requests.download(
                    f"http://{host}:{port}",
                    tmp_path,
                    verify_checks=True,
                )
                
                assert result["etag"] == f'"{md5_hash}"'
                assert result["size"] == content_length
                
                with open(tmp_path, "rb") as f:
                    assert f.read() == content
            finally:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
    
    def test_download_resume_partial(self):
        """Test resuming a partial download."""
        full_content = b"0123456789ABCDEF"
        partial_size = 8
        partial_content = full_content[:partial_size]
        remaining_content = full_content[partial_size:]
        total_size = len(full_content)
        
        request_count = [0]
        
        def handler(sock):
            request_data = sock.recv(1000).decode("utf-8")
            request_count[0] += 1
            
            if "Range:" in request_data and f"bytes={partial_size}-" in request_data:
                response = (
                    "HTTP/1.1 206 Partial Content\r\n"
                    f"Content-Length: {len(remaining_content)}\r\n"
                    f"Content-Range: bytes {partial_size}-{total_size-1}/{total_size}\r\n"
                    "\r\n"
                ).encode("utf-8") + remaining_content
            else:
                response = (
                    "HTTP/1.1 200 OK\r\n"
                    f"Content-Length: {total_size}\r\n"
                    "Accept-Ranges: bytes\r\n"
                    "\r\n"
                ).encode("utf-8") + full_content
            
            sock.sendall(response)
        
        with Server(handler, requests_to_handle=2) as (host, port):
            with tempfile.NamedTemporaryFile(delete=False) as tmp:
                tmp.write(partial_content)
                tmp_path = tmp.name
            
            try:
                result = requests.download(
                    f"http://{host}:{port}",
                    tmp_path,
                    resume=True,
                    verify_checks=True,
                )
                
                assert result["resumed"] is True
                assert result["size"] == total_size
                assert result["content_length"] == total_size
                
                with open(tmp_path, "rb") as f:
                    assert f.read() == full_content
            finally:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
    
    def test_download_resume_not_supported(self):
        """Test that ResumeNotSupportedError is raised when server doesn't support Range."""
        content = b"Content that cannot be resumed."
        content_length = len(content)
        
        response = (
            "HTTP/1.1 200 OK\r\n"
            f"Content-Length: {content_length}\r\n"
            "Accept-Ranges: none\r\n"
            "\r\n"
        ).encode("utf-8") + content
        
        def handler(sock):
            sock.recv(1000)
            sock.sendall(response)
        
        with Server(handler) as (host, port):
            with tempfile.NamedTemporaryFile(delete=False) as tmp:
                tmp.write(b"partial")
                tmp_path = tmp.name
            
            try:
                with pytest.raises(ResumeNotSupportedError):
                    requests.download(
                        f"http://{host}:{port}",
                        tmp_path,
                        resume=True,
                        verify_checks=True,
                    )
            finally:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
    
    def test_download_content_length_mismatch_after_download(self):
        """Test that ContentLengthMismatchError is raised when file size doesn't match expected.
        
        This tests the verification logic that runs after a successful download.
        We mock the file size to simulate a mismatch.
        """
        content = b"Test content for length verification."
        content_length = len(content)
        wrong_expected_length = content_length + 100
        
        response = (
            "HTTP/1.1 200 OK\r\n"
            f"Content-Length: {content_length}\r\n"
            "\r\n"
        ).encode("utf-8") + content
        
        def handler(sock):
            sock.recv(1000)
            sock.sendall(response)
        
        with Server(handler) as (host, port):
            with tempfile.NamedTemporaryFile(delete=False) as tmp:
                tmp_path = tmp.name
            
            try:
                with mock.patch('os.path.getsize') as mock_getsize:
                    original_getsize = os.path.getsize
                    
                    def side_effect(path):
                        if path == tmp_path:
                            mock_count = getattr(mock_getsize, 'call_count', 0)
                            setattr(mock_getsize, 'call_count', mock_count + 1)
                            if mock_count >= 2:
                                return wrong_expected_length
                        return original_getsize(path)
                    
                    mock_getsize.side_effect = side_effect
                    
                    with pytest.raises(ContentLengthMismatchError):
                        requests.download(
                            f"http://{host}:{port}",
                            tmp_path,
                            verify_checks=True,
                        )
            finally:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
    
    def test_download_skip_verification(self):
        """Test that download works when verification is disabled.
        
        When verify_checks=False, the download should succeed even if
        we would normally perform verification checks.
        """
        content = b"Content for testing without verification."
        content_length = len(content)
        
        response = (
            "HTTP/1.1 200 OK\r\n"
            f"Content-Length: {content_length}\r\n"
            "\r\n"
        ).encode("utf-8") + content
        
        def handler(sock):
            sock.recv(1000)
            sock.sendall(response)
        
        with Server(handler) as (host, port):
            with tempfile.NamedTemporaryFile(delete=False) as tmp:
                tmp_path = tmp.name
            
            try:
                result = requests.download(
                    f"http://{host}:{port}",
                    tmp_path,
                    verify_checks=False,
                )
                
                assert result["size"] == content_length
                
                with open(tmp_path, "rb") as f:
                    assert f.read() == content
            finally:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
    
    def test_download_with_session(self):
        """Test download using Session object."""
        content = b"Download using Session object."
        content_length = len(content)
        
        response = (
            "HTTP/1.1 200 OK\r\n"
            f"Content-Length: {content_length}\r\n"
            "\r\n"
        ).encode("utf-8") + content
        
        def handler(sock):
            sock.recv(1000)
            sock.sendall(response)
        
        with Server(handler) as (host, port):
            with tempfile.NamedTemporaryFile(delete=False) as tmp:
                tmp_path = tmp.name
            
            try:
                with requests.Session() as session:
                    result = session.download(
                        f"http://{host}:{port}",
                        tmp_path,
                        verify_checks=True,
                    )
                
                assert result["size"] == content_length
                
                with open(tmp_path, "rb") as f:
                    assert f.read() == content
            finally:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
    
    def test_download_custom_headers(self):
        """Test download with custom headers."""
        content = b"Download with custom headers."
        content_length = len(content)
        
        received_headers = {}
        
        def handler(sock):
            request_data = sock.recv(1000).decode("utf-8")
            lines = request_data.split("\r\n")
            for line in lines[1:]:
                if ": " in line:
                    key, value = line.split(": ", 1)
                    received_headers[key] = value
            
            response = (
                "HTTP/1.1 200 OK\r\n"
                f"Content-Length: {content_length}\r\n"
                "\r\n"
            ).encode("utf-8") + content
            sock.sendall(response)
        
        with Server(handler) as (host, port):
            with tempfile.NamedTemporaryFile(delete=False) as tmp:
                tmp_path = tmp.name
            
            try:
                custom_headers = {"X-Custom-Header": "test-value", "User-Agent": "TestAgent/1.0"}
                result = requests.download(
                    f"http://{host}:{port}",
                    tmp_path,
                    headers=custom_headers,
                    verify_checks=True,
                )
                
                assert "X-Custom-Header" in received_headers
                assert received_headers["X-Custom-Header"] == "test-value"
                assert received_headers["User-Agent"] == "TestAgent/1.0"
                
                with open(tmp_path, "rb") as f:
                    assert f.read() == content
            finally:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
    
    def test_download_etag_verification_logic(self):
        """Test the ETag verification logic by testing _compute_file_hash directly.
        
        This tests that the file hash computation works correctly,
        which is used for ETag verification.
        """
        content = b"Test content for hash computation."
        expected_hash = hashlib.md5(content).hexdigest()
        
        with tempfile.NamedTemporaryFile(delete=False) as tmp:
            tmp.write(content)
            tmp_path = tmp.name
        
        try:
            with requests.Session() as session:
                actual_hash = session._compute_file_hash(tmp_path)
            
            assert actual_hash == expected_hash
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
    
    def test_download_no_verification_headers(self):
        """Test download when server doesn't provide verification headers.
        
        When Content-Length and ETag are not available, verification
        should be skipped without errors.
        """
        content = b"Content without verification headers."
        
        response = (
            "HTTP/1.1 200 OK\r\n"
            "Transfer-Encoding: chunked\r\n"
            "\r\n"
            f"{len(content):X}\r\n"
        ).encode("utf-8") + content + b"\r\n0\r\n\r\n"
        
        def handler(sock):
            sock.recv(1000)
            sock.sendall(response)
        
        with Server(handler) as (host, port):
            with tempfile.NamedTemporaryFile(delete=False) as tmp:
                tmp_path = tmp.name
            
            try:
                result = requests.download(
                    f"http://{host}:{port}",
                    tmp_path,
                    verify_checks=True,
                )
                
                assert result["content_length"] is None
                assert result["etag"] is None
            finally:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
