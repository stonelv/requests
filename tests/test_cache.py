import threading
import time
from collections import OrderedDict

import pytest
import requests
from requests.adapters import (
    MAX_LOCKS,
    BaseCache,
    CacheAdapter,
    CacheEntry,
    InMemoryCache,
)


class TestCacheEntry:
    def test_cache_entry_no_ttl(self):
        response = requests.Response()
        response.status_code = 200
        entry = CacheEntry(response, ttl=None)
        assert entry.is_expired is False

    def test_cache_entry_with_ttl_not_expired(self):
        response = requests.Response()
        response.status_code = 200
        entry = CacheEntry(response, ttl=100)
        assert entry.is_expired is False

    def test_cache_entry_with_ttl_expired(self):
        response = requests.Response()
        response.status_code = 200
        entry = CacheEntry(response, ttl=0.01)
        time.sleep(0.02)
        assert entry.is_expired is True


class TestBaseCacheInterface:
    def test_base_cache_is_abstract(self):
        with pytest.raises(TypeError):
            BaseCache()

    def test_in_memory_cache_implements_base_cache(self):
        cache = InMemoryCache()
        assert isinstance(cache, BaseCache)


class TestInMemoryCache:
    @pytest.fixture
    def cache(self):
        return InMemoryCache(maxsize=10)

    @pytest.fixture
    def sample_response(self):
        response = requests.Response()
        response.status_code = 200
        response._content = b"test content"
        response._content_consumed = True
        response.url = "http://test.com/"
        return response

    def test_set_and_get(self, cache, sample_response):
        cache.set("key1", sample_response)
        cached = cache.get("key1")
        assert cached is not None
        assert cached.status_code == 200
        assert cached._content == b"test content"

    def test_get_nonexistent(self, cache):
        cached = cache.get("nonexistent")
        assert cached is None

    def test_get_quietly_does_not_record_stats(self, cache, sample_response):
        cache.set("key1", sample_response)
        stats_before = cache.stats()
        assert stats_before["hits"] == 0
        
        cached = cache.get_quietly("key1")
        assert cached is not None
        
        stats_after = cache.stats()
        assert stats_after["hits"] == 0

    def test_delete(self, cache, sample_response):
        cache.set("key1", sample_response)
        assert cache.delete("key1") is True
        assert cache.get("key1") is None
        assert cache.delete("nonexistent") is False

    def test_clear(self, cache, sample_response):
        cache.set("key1", sample_response)
        cache.set("key2", sample_response)
        
        stats_before = cache.stats()
        assert stats_before["size"] == 2
        
        cache.clear()
        
        stats_after = cache.stats()
        assert stats_after["size"] == 0
        assert stats_after["hits"] == 0
        assert stats_after["misses"] == 0
        assert stats_after["sets"] == 0
        assert stats_after["deletes"] == 0

    def test_stats(self, cache, sample_response):
        cache.set("key1", sample_response)
        cache.get("key1")
        cache.get("key1")
        cache.get("nonexistent")
        
        stats = cache.stats()
        assert stats["hits"] == 2
        assert stats["misses"] == 1
        assert stats["sets"] == 1
        assert stats["size"] == 1

    def test_record_hit(self, cache):
        stats_before = cache.stats()
        assert stats_before["hits"] == 0
        
        cache.record_hit()
        cache.record_hit()
        
        stats_after = cache.stats()
        assert stats_after["hits"] == 2

    def test_record_miss(self, cache):
        stats_before = cache.stats()
        assert stats_before["misses"] == 0
        
        cache.record_miss()
        cache.record_miss()
        
        stats_after = cache.stats()
        assert stats_after["misses"] == 2

    def test_ttl_expiration(self, cache, sample_response):
        cache.set("key1", sample_response, ttl=0.1)
        assert cache.get("key1") is not None
        time.sleep(0.15)
        assert cache.get("key1") is None

    def test_lru_eviction(self, sample_response):
        cache = InMemoryCache(maxsize=3)
        for i in range(5):
            cache.set(f"key{i}", sample_response)
        
        stats = cache.stats()
        assert stats["size"] == 3
        assert cache.get("key0") is None
        assert cache.get("key1") is None

    def test_copy_response_is_deep(self, cache, sample_response):
        cache.set("key1", sample_response)
        cached = cache.get("key1")
        
        assert cached is not sample_response
        assert cached._content == sample_response._content
        
        cached._content = b"modified"
        cached2 = cache.get("key1")
        assert cached2._content == b"test content"


class TestCacheAdapter:
    @pytest.fixture
    def cache(self):
        return InMemoryCache(maxsize=10)

    @pytest.fixture
    def adapter(self, cache):
        return CacheAdapter(cache=cache, ttl=300)

    @pytest.fixture
    def sample_response(self):
        response = requests.Response()
        response.status_code = 200
        response._content = b"test"
        response._content_consumed = True
        response.url = "http://test.com/"
        return response

    def test_generate_cache_key_query_params_order_independent(self, adapter):
        req1 = requests.Request(
            method="GET", url="http://test.com/path?a=1&b=2"
        ).prepare()
        req2 = requests.Request(
            method="GET", url="http://test.com/path?b=2&a=1"
        ).prepare()

        key1 = adapter._generate_cache_key(req1)
        key2 = adapter._generate_cache_key(req2)

        assert key1 == key2

    def test_generate_cache_key_different_methods(self, adapter):
        req_get = requests.Request(
            method="GET", url="http://test.com/path"
        ).prepare()
        req_post = requests.Request(
            method="POST", url="http://test.com/path"
        ).prepare()

        key_get = adapter._generate_cache_key(req_get)
        key_post = adapter._generate_cache_key(req_post)

        assert key_get != key_post

    def test_normalize_url(self, adapter):
        url1 = "http://test.com/path?z=3&a=1&m=2"
        url2 = "http://test.com/path?a=1&m=2&z=3"
        
        normalized1 = adapter._normalize_url(url1)
        normalized2 = adapter._normalize_url(url2)
        
        assert normalized1 == normalized2
        assert "a=1" in normalized1
        assert "m=2" in normalized1
        assert "z=3" in normalized1

    def test_should_cache_get_only_by_default(self, adapter):
        req_get = requests.Request(method="GET", url="http://test.com/").prepare()
        req_post = requests.Request(method="POST", url="http://test.com/").prepare()

        assert adapter._should_cache(req_get) is True
        assert adapter._should_cache(req_post) is False

    def test_should_cache_status_codes(self, adapter, sample_response):
        req = requests.Request(method="GET", url="http://test.com/").prepare()
        
        response_200 = sample_response
        response_200.status_code = 200
        
        response_500 = requests.Response()
        response_500.status_code = 500
        
        assert adapter._should_cache(req, response_200) is True
        assert adapter._should_cache(req, response_500) is False

    def test_invalidate_url(self, adapter, cache, sample_response):
        def mock_send(request, **kwargs):
            return sample_response
        
        adapter._adapter.send = mock_send
        
        url = "http://test.com/path"
        req = requests.Request(method="GET", url=url).prepare()
        
        adapter.send(req)
        
        stats_before = cache.stats()
        assert stats_before["size"] == 1
        
        adapter.invalidate_url(url)
        
        stats_after = cache.stats()
        assert stats_after["size"] == 0
        assert stats_after["deletes"] == 1

    def test_invalidate_all(self, adapter, cache, sample_response):
        cache.set("key1", sample_response)
        cache.set("key2", sample_response)
        
        assert cache.stats()["size"] == 2
        
        adapter.invalidate_all()
        
        assert cache.stats()["size"] == 0

    def test_stats_delegation(self, adapter, cache, sample_response):
        cache.set("key1", sample_response)
        cache.get("key1")
        
        adapter_stats = adapter.stats()
        cache_stats = cache.stats()
        
        assert adapter_stats["hits"] == cache_stats["hits"]
        assert adapter_stats["sets"] == cache_stats["sets"]

    def test_cache_property(self, adapter, cache):
        assert adapter.cache is cache


class TestConcurrentRequestLocking:
    @pytest.fixture
    def cache(self):
        return InMemoryCache(maxsize=100)

    @pytest.fixture
    def adapter(self, cache):
        return CacheAdapter(cache=cache, ttl=300)

    @pytest.fixture
    def sample_response(self):
        response = requests.Response()
        response.status_code = 200
        response._content = b"mock response"
        response._content_consumed = True
        response.url = "http://test.com/api"
        return response

    def test_concurrent_same_key_single_request(self, adapter, sample_response):
        request_count = [0]
        count_lock = threading.Lock()

        def mock_send(request, **kwargs):
            with count_lock:
                request_count[0] += 1
            time.sleep(0.05)
            return sample_response

        adapter._adapter.send = mock_send

        num_threads = 10
        results = [None] * num_threads

        def make_request(index):
            req = requests.Request(
                method="GET", url="http://test.com/api?key=value"
            ).prepare()
            results[index] = adapter.send(req)

        threads = []
        for i in range(num_threads):
            t = threading.Thread(target=make_request, args=(i,))
            threads.append(t)

        for t in threads:
            t.start()

        for t in threads:
            t.join()

        assert request_count[0] == 1

        for result in results:
            assert result is not None
            assert result.status_code == 200

        stats = adapter.cache.stats()
        assert stats["hits"] == num_threads - 1
        assert stats["misses"] == 1

    def test_concurrent_different_keys_multiple_requests(self, adapter, sample_response):
        request_count = [0]
        count_lock = threading.Lock()

        def mock_send(request, **kwargs):
            with count_lock:
                request_count[0] += 1
            time.sleep(0.05)
            return sample_response

        adapter._adapter.send = mock_send

        num_threads = 5
        results = [None] * num_threads

        def make_request(index):
            req = requests.Request(
                method="GET", url=f"http://test.com/api?key={index}"
            ).prepare()
            results[index] = adapter.send(req)

        threads = []
        for i in range(num_threads):
            t = threading.Thread(target=make_request, args=(i,))
            threads.append(t)

        for t in threads:
            t.start()

        for t in threads:
            t.join()

        assert request_count[0] == num_threads

        stats = adapter.cache.stats()
        assert stats["hits"] == 0
        assert stats["misses"] == num_threads

    def test_lock_dict_lru_eviction(self):
        adapter = CacheAdapter(ttl=300)
        
        for i in range(MAX_LOCKS + 10):
            key = f"key_{i}"
            adapter._get_or_create_lock(key)
        
        assert len(adapter._request_locks) <= MAX_LOCKS
        
        for i in range(MAX_LOCKS + 10):
            key = f"key_{i}"
            if key in adapter._request_locks:
                adapter._request_locks.move_to_end(key)
        
        assert len(adapter._request_locks) <= MAX_LOCKS


class TestIntegrationWithSession:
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
        assert r1.status_code == 200
        assert call_count[0] == 1

        r2 = session.get(url)
        assert r2.status_code == 200
        assert call_count[0] == 1

        stats = cache_adapter.stats()
        assert stats["hits"] == 1
        assert stats["misses"] == 1

        session.close()


class TestCacheableStatusCodes:
    @pytest.fixture
    def adapter(self):
        return CacheAdapter(ttl=300)

    @pytest.fixture
    def sample_request(self):
        return requests.Request(method="GET", url="http://test.com/").prepare()

    def test_cacheable_status_codes(self, adapter, sample_request):
        cacheable_codes = [200, 203, 204, 206, 300, 301, 404, 405, 410, 414, 501]
        
        for code in cacheable_codes:
            response = requests.Response()
            response.status_code = code
            assert adapter._should_cache(sample_request, response) is True

    def test_non_cacheable_status_codes(self, adapter, sample_request):
        non_cacheable_codes = [400, 401, 403, 500, 502, 503]
        
        for code in non_cacheable_codes:
            response = requests.Response()
            response.status_code = code
            assert adapter._should_cache(sample_request, response) is False
