import threading
import time

import pytest
import requests
from requests.adapters import (
    BaseCache,
    CacheAdapter,
    CacheEntry,
    InMemoryCache,
    LockWrapper,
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

    def test_base_cache_stats_is_optional(self):
        class MinimalCache(BaseCache):
            def get(self, key):
                return None

            def set(self, key, response, ttl=None):
                pass

            def delete(self, key):
                return False

            def clear(self):
                pass

        cache = MinimalCache()
        assert cache.stats() == {}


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

    def test_stats_returns_size_and_maxsize(self, cache, sample_response):
        cache.set("key1", sample_response)
        stats = cache.stats()
        assert stats["size"] == 1
        assert stats["maxsize"] == 10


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
        
        assert len(adapter._request_locks) == 0
        
        stats_before = adapter.stats()
        assert stats_before["sets"] == 1
        
        adapter.invalidate_url(url)
        
        stats_after = adapter.stats()
        assert stats_after["deletes"] == 1

    def test_invalidate_all(self, adapter, cache, sample_response):
        cache.set("key1", sample_response)
        cache.set("key2", sample_response)
        
        adapter._record_set()
        adapter._record_set()
        
        assert cache.stats()["size"] == 2
        assert adapter.stats()["sets"] == 2
        
        adapter.invalidate_all()
        
        assert cache.stats()["size"] == 0
        assert adapter.stats()["sets"] == 0

    def test_stats_delegation(self, adapter, sample_response):
        def mock_send(request, **kwargs):
            return sample_response
        
        adapter._adapter.send = mock_send
        
        req = requests.Request(method="GET", url="http://test.com/").prepare()
        
        adapter.send(req)
        adapter.send(req)
        
        stats = adapter.stats()
        assert stats["hits"] == 1
        assert stats["misses"] == 1
        assert stats["sets"] == 1

    def test_cache_property(self, adapter, cache):
        assert adapter.cache is cache

    def test_locks_removed_after_request(self, adapter, sample_response):
        def mock_send(request, **kwargs):
            time.sleep(0.01)
            return sample_response
        
        adapter._adapter.send = mock_send
        
        req = requests.Request(method="GET", url="http://test.com/").prepare()
        
        adapter.send(req)
        
        assert len(adapter._request_locks) == 0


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

        stats = adapter.stats()
        assert stats["hits"] == num_threads - 1
        assert stats["misses"] == 1

        assert len(adapter._request_locks) == 0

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

        stats = adapter.stats()
        assert stats["hits"] == 0
        assert stats["misses"] == num_threads

        assert len(adapter._request_locks) == 0


class TestHighCardinalityConcurrency:
    """
    高基数并发场景测试：
    - 模拟大量不同 key 的请求
    - 验证同 key 仍只触发一次真实请求
    - 验证锁不会无界增长（请求完成后清理锁）
    """

    @pytest.fixture
    def adapter(self):
        return CacheAdapter(ttl=300)

    @pytest.fixture
    def sample_response(self):
        response = requests.Response()
        response.status_code = 200
        response._content = b"response"
        response._content_consumed = True
        return response

    def test_high_cardinality_same_key_still_single_request(self, adapter, sample_response):
        """
        高基数场景下，同 key 仍只触发一次真实请求。
        
        场景：
        - 有 100 个不同的 key（高基数）
        - 每个 key 有 10 个并发请求
        - 验证每个 key 只触发一次真实请求
        """
        request_counts = {}
        count_lock = threading.Lock()

        def mock_send(request, **kwargs):
            key = request.url
            with count_lock:
                if key not in request_counts:
                    request_counts[key] = 0
                request_counts[key] += 1
            time.sleep(0.02)
            return sample_response

        adapter._adapter.send = mock_send

        num_unique_keys = 50
        requests_per_key = 10
        total_threads = num_unique_keys * requests_per_key
        
        results = [None] * total_threads

        def make_request(thread_idx):
            key_idx = thread_idx % num_unique_keys
            req = requests.Request(
                method="GET", url=f"http://test.com/api?key={key_idx}"
            ).prepare()
            results[thread_idx] = adapter.send(req)

        threads = []
        for i in range(total_threads):
            t = threading.Thread(target=make_request, args=(i,))
            threads.append(t)

        for t in threads:
            t.start()

        for t in threads:
            t.join()

        assert len(request_counts) == num_unique_keys
        for key, count in request_counts.items():
            assert count == 1, f"Key {key} was requested {count} times, expected 1"

        stats = adapter.stats()
        expected_hits = total_threads - num_unique_keys
        assert stats["hits"] == expected_hits
        assert stats["misses"] == num_unique_keys
        assert stats["sets"] == num_unique_keys

        assert len(adapter._request_locks) == 0

    def test_locks_cleaned_up_after_high_cardinality_requests(self, adapter, sample_response):
        """
        验证高基数请求后锁被正确清理，不会无界增长。
        """
        def mock_send(request, **kwargs):
            time.sleep(0.01)
            return sample_response

        adapter._adapter.send = mock_send

        num_keys = 200

        def make_request(key_idx):
            req = requests.Request(
                method="GET", url=f"http://test.com/api?key={key_idx}"
            ).prepare()
            adapter.send(req)

        threads = []
        for i in range(num_keys):
            t = threading.Thread(target=make_request, args=(i,))
            threads.append(t)

        for t in threads:
            t.start()

        for t in threads:
            t.join()

        assert len(adapter._request_locks) == 0

    def test_concurrent_requests_to_same_key_while_others_in_flight(self, adapter, sample_response):
        """
        验证：当其他 key 的请求正在进行时，同 key 的新请求仍只触发一次。
        
        场景：
        - 线程 A 开始请求 key_0（慢请求）
        - 线程 B 开始请求 key_1（慢请求）
        - 线程 C、D、E 请求 key_0
        - 验证 key_0 只触发一次真实请求
        """
        request_counts = {}
        count_lock = threading.Lock()
        start_event = threading.Event()

        def mock_send(request, **kwargs):
            key = request.url
            start_event.wait(timeout=2)
            with count_lock:
                if key not in request_counts:
                    request_counts[key] = 0
                request_counts[key] += 1
            time.sleep(0.05)
            return sample_response

        adapter._adapter.send = mock_send

        results = []
        
        def make_request(key, result_list):
            req = requests.Request(
                method="GET", url=f"http://test.com/api?key={key}"
            ).prepare()
            result_list.append(adapter.send(req))

        key0_results = []
        key1_results = []

        t_key0_1 = threading.Thread(target=make_request, args=("key0", key0_results))
        t_key1_1 = threading.Thread(target=make_request, args=("key1", key1_results))
        
        t_key0_1.start()
        t_key1_1.start()
        
        time.sleep(0.01)
        
        t_key0_2 = threading.Thread(target=make_request, args=("key0", key0_results))
        t_key0_3 = threading.Thread(target=make_request, args=("key0", key0_results))
        t_key0_4 = threading.Thread(target=make_request, args=("key0", key0_results))
        
        start_event.set()
        
        t_key0_2.start()
        t_key0_3.start()
        t_key0_4.start()
        
        t_key0_1.join()
        t_key1_1.join()
        t_key0_2.join()
        t_key0_3.join()
        t_key0_4.join()

        assert request_counts.get("http://test.com/api?key=key0", 0) == 1
        assert request_counts.get("http://test.com/api?key=key1", 0) == 1

        assert len(key0_results) == 4
        assert len(key1_results) == 1

        assert len(adapter._request_locks) == 0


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


class TestLockWrapper:
    def test_lock_wrapper_initialization(self):
        wrapper = LockWrapper()
        assert wrapper.ref_count == 0
        assert hasattr(wrapper.lock, "acquire")
        assert hasattr(wrapper.lock, "release")

    def test_lock_wrapper_can_acquire_and_release(self):
        wrapper = LockWrapper()
        assert wrapper.lock.acquire(blocking=False) is True
        wrapper.lock.release()


class TestLockRaceConditionRegression:
    """
    竞态回归测试：验证引用计数机制彻底解决了"删除锁后创建新锁"的竞态问题。

    旧实现的问题：
    1. 线程 A 获取锁 key_0，执行请求
    2. 线程 B 尝试获取锁 key_0，发现锁存在，等待
    3. 线程 A 完成，删除锁 key_0
    4. 线程 C 尝试获取锁 key_0，发现锁不存在，创建新锁
    5. 线程 B 和线程 C 现在持有不同的锁对象，导致同 key 并发

    新实现的解决方案（引用计数）：
    1. 线程 A 调用 _acquire_lock，ref_count = 1
    2. 线程 B 调用 _acquire_lock，ref_count = 2（使用同一个锁）
    3. 线程 A 完成，调用 _release_lock，ref_count = 1（不删除锁）
    4. 线程 C 调用 _acquire_lock，ref_count = 2（仍然使用同一个锁）
    5. 所有线程都使用同一个锁对象，同 key 只触发一次请求
    """

    @pytest.fixture
    def adapter(self):
        return CacheAdapter(ttl=300)

    @pytest.fixture
    def sample_response(self):
        response = requests.Response()
        response.status_code = 200
        response._content = b"response"
        response._content_consumed = True
        return response

    def test_ref_count_prevents_lock_deletion_while_others_waiting(self, adapter, sample_response):
        """
        验证：当有线程在等待锁时，锁不会被删除。

        这个测试通过以下方式验证：
        1. 线程 A 开始请求（慢请求）
        2. 线程 B、C、D 在 A 完成前开始请求同一个 key
        3. 验证：即使 A 先完成，B、C、D 仍然使用同一个锁
        4. 最终验证：所有线程只触发一次真实请求
        """
        request_count = [0]
        count_lock = threading.Lock()
        
        start_event = threading.Event()
        continue_event = threading.Event()

        def mock_send(request, **kwargs):
            start_event.set()
            with count_lock:
                request_count[0] += 1
            continue_event.wait(timeout=2)
            time.sleep(0.01)
            return sample_response

        adapter._adapter.send = mock_send

        results = []
        lock_wrappers_used = []
        lock_wrappers_lock = threading.Lock()

        def make_request():
            req = requests.Request(
                method="GET", url="http://test.com/api?key=race"
            ).prepare()
            
            cache_key = adapter._generate_cache_key(req)
            
            lock_wrapper = adapter._acquire_lock(cache_key)
            with lock_wrappers_lock:
                lock_wrappers_used.append(lock_wrapper)
            
            try:
                with lock_wrapper.lock:
                    cached = adapter._cache.get(cache_key)
                    if cached is not None:
                        results.append(cached)
                        return
                    
                    response = adapter._adapter.send(request=req)
                    adapter._cache.set(cache_key, response, adapter._ttl)
                    results.append(response)
            finally:
                adapter._release_lock(cache_key)

        t1 = threading.Thread(target=make_request)
        t2 = threading.Thread(target=make_request)
        t3 = threading.Thread(target=make_request)
        t4 = threading.Thread(target=make_request)

        t1.start()
        start_event.wait(timeout=2)

        t2.start()
        t3.start()
        t4.start()

        time.sleep(0.01)

        continue_event.set()

        t1.join()
        t2.join()
        t3.join()
        t4.join()

        assert request_count[0] == 1, f"Expected 1 request, got {request_count[0]}"

        assert len(lock_wrappers_used) == 4
        first_wrapper = lock_wrappers_used[0]
        for wrapper in lock_wrappers_used[1:]:
            assert wrapper is first_wrapper, "All threads should use the same LockWrapper object"

        assert len(adapter._request_locks) == 0, "All locks should be cleaned up after all threads finish"

    def test_acquire_release_ref_count_behavior(self, adapter):
        """
        验证 _acquire_lock 和 _release_lock 的引用计数行为。
        """
        key = "test_key"

        wrapper1 = adapter._acquire_lock(key)
        assert key in adapter._request_locks
        assert adapter._request_locks[key].ref_count == 1

        wrapper2 = adapter._acquire_lock(key)
        assert adapter._request_locks[key].ref_count == 2
        assert wrapper1 is wrapper2

        adapter._release_lock(key)
        assert key in adapter._request_locks
        assert adapter._request_locks[key].ref_count == 1

        adapter._release_lock(key)
        assert key not in adapter._request_locks

    def test_race_condition_with_timing_control(self, adapter, sample_response):
        """
        更精细的竞态测试：控制线程执行顺序来模拟问题场景。

        场景：
        1. 线程 A 获取锁，开始执行
        2. 线程 B 尝试获取锁，等待
        3. 线程 A 完成，调用 _release_lock（ref_count 从 2 变为 1，不删除）
        4. 线程 C 尝试获取锁（发现锁存在，ref_count 从 1 变为 2）
        5. 线程 B 获取到锁
        6. 验证：B 和 C 使用同一个锁，没有并发
        """
        request_count = [0]
        count_lock = threading.Lock()
        
        a_started = threading.Event()
        a_continue = threading.Event()
        b_started = threading.Event()
        all_done = threading.Event()

        lock_wrappers_used = {}
        lock_wrappers_lock = threading.Lock()

        original_acquire = adapter._acquire_lock
        
        def tracked_acquire(key):
            wrapper = original_acquire(key)
            with lock_wrappers_lock:
                lock_wrappers_used[key] = wrapper
            return wrapper
        
        adapter._acquire_lock = tracked_acquire

        def mock_send(request, **kwargs):
            a_started.set()
            with count_lock:
                request_count[0] += 1
            a_continue.wait(timeout=2)
            time.sleep(0.01)
            return sample_response

        adapter._adapter.send = mock_send

        def make_request():
            req = requests.Request(
                method="GET", url="http://test.com/api?key=timing"
            ).prepare()
            adapter.send(req)

        t1 = threading.Thread(target=make_request)
        t2 = threading.Thread(target=make_request)
        t3 = threading.Thread(target=make_request)

        t1.start()
        a_started.wait(timeout=2)
        
        t2.start()
        time.sleep(0.01)
        t3.start()
        
        a_continue.set()
        
        t1.join()
        t2.join()
        t3.join()

        assert request_count[0] == 1, f"Expected 1 request, got {request_count[0]}"

        cache_key = adapter._generate_cache_key(
            requests.Request(method="GET", url="http://test.com/api?key=timing").prepare()
        )
        assert len(lock_wrappers_used) == 1, "All threads should use same key"
        assert len(adapter._request_locks) == 0

    def test_multiple_keys_independent_locks(self, adapter, sample_response):
        """
        验证：不同 key 使用不同的锁，互不干扰。
        """
        request_counts = {}
        count_lock = threading.Lock()
        
        start_events = {}
        continue_events = {}
        for key in ["key1", "key2", "key3"]:
            start_events[key] = threading.Event()
            continue_events[key] = threading.Event()

        def mock_send(request, **kwargs):
            key = request.url.split("=")[-1]
            start_events[key].set()
            with count_lock:
                if key not in request_counts:
                    request_counts[key] = 0
                request_counts[key] += 1
            continue_events[key].wait(timeout=2)
            return sample_response

        adapter._adapter.send = mock_send

        def make_request(key):
            req = requests.Request(
                method="GET", url=f"http://test.com/api?key={key}"
            ).prepare()
            adapter.send(req)

        t1 = threading.Thread(target=make_request, args=("key1",))
        t2 = threading.Thread(target=make_request, args=("key2",))
        t3 = threading.Thread(target=make_request, args=("key3",))

        t1.start()
        t2.start()
        t3.start()

        for key in ["key1", "key2", "key3"]:
            start_events[key].wait(timeout=2)

        for key in ["key1", "key2", "key3"]:
            continue_events[key].set()

        t1.join()
        t2.join()
        t3.join()

        for key in ["key1", "key2", "key3"]:
            assert request_counts.get(key, 0) == 1, f"Key {key} should have exactly 1 request"

        assert len(adapter._request_locks) == 0
