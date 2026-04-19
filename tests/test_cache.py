import os
import sys

project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
src_path = os.path.join(project_root, "src")
sys.path.insert(0, src_path)

import threading
import time
import unittest
from unittest.mock import MagicMock, patch

import requests
from requests.adapters import BaseCache, CacheAdapter, CacheEntry, InMemoryCache


class TestCacheEntry(unittest.TestCase):
    def test_cache_entry_no_ttl(self):
        response = requests.Response()
        response.status_code = 200
        entry = CacheEntry(response, ttl=None)
        self.assertFalse(entry.is_expired)

    def test_cache_entry_with_ttl_not_expired(self):
        response = requests.Response()
        response.status_code = 200
        entry = CacheEntry(response, ttl=100)
        self.assertFalse(entry.is_expired)

    def test_cache_entry_with_ttl_expired(self):
        response = requests.Response()
        response.status_code = 200
        entry = CacheEntry(response, ttl=0.01)
        time.sleep(0.02)
        self.assertTrue(entry.is_expired)


class TestInMemoryCache(unittest.TestCase):
    def setUp(self):
        self.cache = InMemoryCache(maxsize=10)

    def create_response(self, status_code=200, content=b"test"):
        response = requests.Response()
        response.status_code = status_code
        response._content = content
        response._content_consumed = True
        response.url = "http://test.com/"
        return response

    def test_set_and_get(self):
        response = self.create_response()
        self.cache.set("key1", response)
        cached = self.cache.get("key1")
        self.assertIsNotNone(cached)
        self.assertEqual(cached.status_code, 200)
        self.assertEqual(cached._content, b"test")

    def test_get_nonexistent(self):
        cached = self.cache.get("nonexistent")
        self.assertIsNone(cached)

    def test_delete(self):
        response = self.create_response()
        self.cache.set("key1", response)
        self.assertTrue(self.cache.delete("key1"))
        self.assertIsNone(self.cache.get("key1"))
        self.assertFalse(self.cache.delete("nonexistent"))

    def test_clear(self):
        self.cache.set("key1", self.create_response())
        self.cache.set("key2", self.create_response())
        stats_before = self.cache.stats()
        self.assertEqual(stats_before["size"], 2)
        self.cache.clear()
        stats_after = self.cache.stats()
        self.assertEqual(stats_after["size"], 0)
        self.assertEqual(stats_after["hits"], 0)
        self.assertEqual(stats_after["misses"], 0)
        self.assertEqual(stats_after["sets"], 0)
        self.assertEqual(stats_after["deletes"], 0)

    def test_stats(self):
        self.cache.set("key1", self.create_response())
        self.cache.get("key1")
        self.cache.get("key1")
        self.cache.get("nonexistent")
        stats = self.cache.stats()
        self.assertEqual(stats["hits"], 2)
        self.assertEqual(stats["misses"], 1)
        self.assertEqual(stats["sets"], 1)
        self.assertEqual(stats["size"], 1)

    def test_ttl_expiration(self):
        response = self.create_response()
        self.cache.set("key1", response, ttl=0.1)
        self.assertIsNotNone(self.cache.get("key1"))
        time.sleep(0.15)
        self.assertIsNone(self.cache.get("key1"))

    def test_lru_eviction(self):
        cache = InMemoryCache(maxsize=3)
        for i in range(5):
            cache.set(f"key{i}", self.create_response())
        stats = cache.stats()
        self.assertEqual(stats["size"], 3)
        self.assertIsNone(cache.get("key0"))
        self.assertIsNone(cache.get("key1"))

    def test_copy_response(self):
        original = self.create_response(content=b"original")
        self.cache.set("key1", original)
        cached = self.cache.get("key1")
        self.assertIsNot(cached, original)
        self.assertEqual(cached._content, original._content)
        cached._content = b"modified"
        cached2 = self.cache.get("key1")
        self.assertEqual(cached2._content, b"original")


class TestCacheAdapter(unittest.TestCase):
    def setUp(self):
        self.cache = InMemoryCache(maxsize=10)
        self.adapter = CacheAdapter(cache=self.cache, ttl=300)

    def create_response(self, status_code=200, content=b"test"):
        response = requests.Response()
        response.status_code = status_code
        response._content = content
        response._content_consumed = True
        response.url = "http://test.com/"
        return response

    def test_generate_cache_key(self):
        req1 = requests.Request(method="GET", url="http://test.com/path?a=1").prepare()
        req2 = requests.Request(method="GET", url="http://test.com/path?a=1").prepare()
        req3 = requests.Request(method="GET", url="http://test.com/path?a=2").prepare()
        req4 = requests.Request(method="POST", url="http://test.com/path?a=1").prepare()

        key1 = self.adapter._generate_cache_key(req1)
        key2 = self.adapter._generate_cache_key(req2)
        key3 = self.adapter._generate_cache_key(req3)
        key4 = self.adapter._generate_cache_key(req4)

        self.assertEqual(key1, key2)
        self.assertNotEqual(key1, key3)
        self.assertNotEqual(key1, key4)

    def test_should_cache(self):
        req_get = requests.Request(method="GET", url="http://test.com/").prepare()
        req_post = requests.Request(method="POST", url="http://test.com/").prepare()

        self.assertTrue(self.adapter._should_cache(req_get))
        self.assertFalse(self.adapter._should_cache(req_post))

        response_200 = self.create_response(status_code=200)
        response_500 = self.create_response(status_code=500)

        self.assertTrue(self.adapter._should_cache(req_get, response_200))
        self.assertFalse(self.adapter._should_cache(req_get, response_500))

    def test_invalidate_url(self):
        def mock_send(request, **kwargs):
            return self.create_response()
        
        self.adapter._adapter.send = mock_send
        
        url = "http://test.com/path"
        req = requests.Request(method="GET", url=url).prepare()
        
        self.adapter.send(req)
        
        stats_before = self.cache.stats()
        self.assertEqual(stats_before["size"], 1)
        
        self.adapter.invalidate_url(url)
        
        stats_after = self.cache.stats()
        self.assertEqual(stats_after["size"], 0)
        self.assertEqual(stats_after["deletes"], 1)

    def test_invalidate_all(self):
        self.cache.set("key1", self.create_response())
        self.cache.set("key2", self.create_response())
        self.adapter.invalidate_all()
        self.assertEqual(self.cache.stats()["size"], 0)

    def test_stats_delegation(self):
        self.cache.set("key1", self.create_response())
        self.cache.get("key1")
        stats = self.adapter.stats()
        self.assertEqual(stats["hits"], 1)
        self.assertEqual(stats["sets"], 1)


class TestConcurrentRequestLocking(unittest.TestCase):
    def setUp(self):
        self.cache = InMemoryCache(maxsize=100)
        self.adapter = CacheAdapter(cache=self.cache, ttl=300)
        self.request_count = 0
        self.request_lock = threading.Lock()

    def create_mock_response(self):
        response = requests.Response()
        response.status_code = 200
        response._content = b"mock response"
        response._content_consumed = True
        response.url = "http://test.com/api"
        return response

    def test_concurrent_same_key_single_request(self):
        request_count = [0]
        count_lock = threading.Lock()

        original_send = self.adapter._adapter.send

        def mock_send(request, **kwargs):
            with count_lock:
                request_count[0] += 1
            time.sleep(0.05)
            return self.create_mock_response()

        self.adapter._adapter.send = mock_send

        num_threads = 10
        results = [None] * num_threads

        def make_request(index):
            req = requests.Request(method="GET", url="http://test.com/api?key=value").prepare()
            results[index] = self.adapter.send(req)

        threads = []
        for i in range(num_threads):
            t = threading.Thread(target=make_request, args=(i,))
            threads.append(t)

        for t in threads:
            t.start()

        for t in threads:
            t.join()

        self.assertEqual(request_count[0], 1)

        for result in results:
            self.assertIsNotNone(result)
            self.assertEqual(result.status_code, 200)

        stats = self.cache.stats()
        self.assertEqual(stats["hits"], num_threads - 1)
        self.assertEqual(stats["misses"], 1)

    def test_concurrent_different_keys_multiple_requests(self):
        request_count = [0]
        count_lock = threading.Lock()

        def mock_send(request, **kwargs):
            with count_lock:
                request_count[0] += 1
            time.sleep(0.05)
            return self.create_mock_response()

        self.adapter._adapter.send = mock_send

        num_threads = 5
        results = [None] * num_threads

        def make_request(index):
            req = requests.Request(method="GET", url=f"http://test.com/api?key={index}").prepare()
            results[index] = self.adapter.send(req)

        threads = []
        for i in range(num_threads):
            t = threading.Thread(target=make_request, args=(i,))
            threads.append(t)

        for t in threads:
            t.start()

        for t in threads:
            t.join()

        self.assertEqual(request_count[0], num_threads)

        stats = self.cache.stats()
        self.assertEqual(stats["hits"], 0)
        self.assertEqual(stats["misses"], num_threads)


class TestCachePerformanceComparison(unittest.TestCase):
    def setUp(self):
        self.cache = InMemoryCache(maxsize=100)
        self.cached_adapter = CacheAdapter(cache=self.cache, ttl=300)
        self.regular_adapter = CacheAdapter(cache=None)

    def create_mock_response(self):
        response = requests.Response()
        response.status_code = 200
        response._content = b"x" * 1000
        response._content_consumed = True
        response.url = "http://test.com/api"
        return response

    def test_cache_vs_no_cache_performance(self):
        request_count = [0]

        def mock_send(request, **kwargs):
            request_count[0] += 1
            time.sleep(0.01)
            return self.create_mock_response()

        self.cached_adapter._adapter.send = mock_send
        self.regular_adapter._adapter.send = mock_send

        num_requests = 100
        url = "http://test.com/api?same=key"

        start_time = time.time()
        for _ in range(num_requests):
            req = requests.Request(method="GET", url=url).prepare()
            self.cached_adapter.send(req)
        cached_time = time.time() - start_time
        cached_requests = request_count[0]

        request_count[0] = 0
        self.regular_adapter = CacheAdapter(cache=InMemoryCache(), ttl=0)
        self.regular_adapter._adapter.send = mock_send

        start_time = time.time()
        for _ in range(num_requests):
            req = requests.Request(method="GET", url=url).prepare()
            self.regular_adapter.send(req)
        no_cache_time = time.time() - start_time

        print(f"\n=== Performance Comparison ===")
        print(f"Number of requests: {num_requests}")
        print(f"With cache: {cached_time:.4f}s (actual HTTP requests: {cached_requests})")
        print(f"Without cache (TTL=0): {no_cache_time:.4f}s")
        print(f"Speedup: {no_cache_time / cached_time:.2f}x")

        self.assertLess(cached_time, no_cache_time)
        self.assertEqual(cached_requests, 1)

    def test_cache_hit_rate_impact(self):
        def mock_send(request, **kwargs):
            time.sleep(0.005)
            return self.create_mock_response()

        self.cached_adapter._adapter.send = mock_send

        num_unique_urls = 10
        total_requests = 1000
        urls = [f"http://test.com/api?id={i}" for i in range(num_unique_urls)]

        start_time = time.time()
        for i in range(total_requests):
            url = urls[i % num_unique_urls]
            req = requests.Request(method="GET", url=url).prepare()
            self.cached_adapter.send(req)
        elapsed = time.time() - start_time

        stats = self.cache.stats()
        expected_hits = total_requests - num_unique_urls
        hit_rate = stats["hit_rate"]

        print(f"\n=== Cache Hit Rate Test ===")
        print(f"Total requests: {total_requests}")
        print(f"Unique URLs: {num_unique_urls}")
        print(f"Elapsed time: {elapsed:.4f}s")
        print(f"Cache stats: {stats}")
        print(f"Hit rate: {hit_rate}%")

        self.assertGreater(hit_rate, 90)


class TestIntegrationWithSession(unittest.TestCase):
    def test_session_with_cache_adapter(self):
        session = requests.Session()
        cache = InMemoryCache()
        cache_adapter = CacheAdapter(cache=cache, ttl=300)

        call_count = [0]

        def mock_send(request, **kwargs):
            call_count[0] += 1
            response = requests.Response()
            response.status_code = 200
            response._content = b"cached content"
            response._content_consumed = True
            response.url = request.url
            return response

        cache_adapter._adapter.send = mock_send

        session.mount("http://", cache_adapter)
        session.mount("https://", cache_adapter)

        url = "http://test.com/api/data"

        r1 = session.get(url)
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(call_count[0], 1)

        r2 = session.get(url)
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(call_count[0], 1)

        stats = cache_adapter.stats()
        self.assertEqual(stats["hits"], 1)
        self.assertEqual(stats["misses"], 1)

        session.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
