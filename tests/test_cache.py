import threading

import pytest
import requests
from requests.adapters import (
    BaseCache,
    CacheAdapter,
    CacheEntry,
    InMemoryCache,
    RequestFlight,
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
        import time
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


class TestRequestFlight:
    def test_request_flight_initialization(self):
        flight = RequestFlight()
        assert flight.in_flight is False
        assert flight.ref_count == 0
        assert hasattr(flight, "try_start_flight")
        assert hasattr(flight, "set_result")
        assert hasattr(flight, "wait_for_completion")

    def test_try_start_flight_first_returns_true(self):
        flight = RequestFlight()
        assert flight.try_start_flight() is True
        assert flight.in_flight is True

    def test_try_start_flight_second_returns_false(self):
        flight = RequestFlight()
        assert flight.try_start_flight() is True
        assert flight.try_start_flight() is False

    def test_acquire_release_ref_count(self):
        flight = RequestFlight()
        assert flight.ref_count == 0
        
        flight.acquire()
        assert flight.ref_count == 1
        
        flight.acquire()
        assert flight.ref_count == 2
        
        should_delete = flight.release()
        assert should_delete is False
        assert flight.ref_count == 1
        
        should_delete = flight.release()
        assert should_delete is True
        assert flight.ref_count == 0

    def test_set_result_and_wait_for_completion(self):
        flight = RequestFlight()
        flight.try_start_flight()
        
        expected_response = requests.Response()
        expected_response.status_code = 200
        expected_response._content = b"test"
        
        def set_result_later():
            import time
            time.sleep(0.01)
            flight.set_result(expected_response)
        
        t = threading.Thread(target=set_result_later)
        t.start()
        
        result = flight.wait_for_completion()
        assert result is expected_response
        t.join()

    def test_set_exception_and_wait_for_completion(self):
        flight = RequestFlight()
        flight.try_start_flight()
        
        expected_error = ValueError("test error")
        
        def set_exception_later():
            import time
            time.sleep(0.01)
            flight.set_exception(expected_error)
        
        t = threading.Thread(target=set_exception_later)
        t.start()
        
        with pytest.raises(ValueError) as exc_info:
            flight.wait_for_completion()
        
        assert exc_info.value is expected_error
        t.join()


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

    def test_normalize_url(self, adapter):
        url1 = "http://test.com/path?z=3&a=1&m=2"
        url2 = "http://test.com/path?a=1&m=2&z=3"
        
        normalized1 = adapter._normalize_url(url1)
        normalized2 = adapter._normalize_url(url2)
        
        assert normalized1 == normalized2

    def test_should_cache_get_only_by_default(self, adapter):
        req_get = requests.Request(method="GET", url="http://test.com/").prepare()
        req_post = requests.Request(method="POST", url="http://test.com/").prepare()

        assert adapter._should_cache(req_get) is True
        assert adapter._should_cache(req_post) is False

    def test_invalidate_url(self, adapter, sample_response):
        call_count = [0]

        def mock_send(request, **kwargs):
            call_count[0] += 1
            return sample_response
        
        adapter._adapter.send = mock_send
        
        url = "http://test.com/path"
        
        adapter.send(requests.Request(method="GET", url=url).prepare())
        assert call_count[0] == 1
        
        adapter.send(requests.Request(method="GET", url=url).prepare())
        assert call_count[0] == 1
        
        adapter.invalidate_url(url)
        
        adapter.send(requests.Request(method="GET", url=url).prepare())
        assert call_count[0] == 2

    def test_invalidate_all(self, adapter, sample_response):
        call_count = [0]

        def mock_send(request, **kwargs):
            call_count[0] += 1
            return sample_response
        
        adapter._adapter.send = mock_send
        
        adapter.send(requests.Request(method="GET", url="http://test.com/url1").prepare())
        adapter.send(requests.Request(method="GET", url="http://test.com/url2").prepare())
        assert call_count[0] == 2
        
        adapter.send(requests.Request(method="GET", url="http://test.com/url1").prepare())
        adapter.send(requests.Request(method="GET", url="http://test.com/url2").prepare())
        assert call_count[0] == 2
        
        adapter.invalidate_all()
        
        adapter.send(requests.Request(method="GET", url="http://test.com/url1").prepare())
        adapter.send(requests.Request(method="GET", url="http://test.com/url2").prepare())
        assert call_count[0] == 4

    def test_cache_hit_second_call(self, adapter, sample_response):
        call_count = [0]

        def mock_send(request, **kwargs):
            call_count[0] += 1
            return sample_response
        
        adapter._adapter.send = mock_send
        
        r1 = adapter.send(requests.Request(method="GET", url="http://test.com/data").prepare())
        assert call_count[0] == 1
        assert r1.status_code == 200
        
        r2 = adapter.send(requests.Request(method="GET", url="http://test.com/data").prepare())
        assert call_count[0] == 1
        assert r2.status_code == 200
        
        stats = adapter.stats()
        assert stats["hits"] == 1
        assert stats["misses"] == 1


class TestConcurrentRequestLocking:
    @pytest.fixture
    def adapter(self):
        return CacheAdapter(ttl=300)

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

        start_event = threading.Event()
        continue_event = threading.Event()

        def mock_send(request, **kwargs):
            start_event.set()
            with count_lock:
                request_count[0] += 1
            continue_event.wait(timeout=2)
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

        start_event.wait(timeout=2)
        continue_event.set()

        for t in threads:
            t.join()

        assert request_count[0] == 1

        for result in results:
            assert result is not None
            assert result.status_code == 200

        stats = adapter.stats()
        assert stats["hits"] == num_threads - 1
        assert stats["misses"] == 1

        assert len(adapter._flights) == 0

    def test_concurrent_different_keys_multiple_requests(self, adapter, sample_response):
        request_counts = {}
        count_lock = threading.Lock()

        start_events = {}
        continue_events = {}
        for key in ["key0", "key1", "key2", "key3", "key4"]:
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

        num_threads = 5
        results = [None] * num_threads

        def make_request(index):
            req = requests.Request(
                method="GET", url=f"http://test.com/api?key=key{index}"
            ).prepare()
            results[index] = adapter.send(req)

        threads = []
        for i in range(num_threads):
            t = threading.Thread(target=make_request, args=(i,))
            threads.append(t)

        for t in threads:
            t.start()

        for key in start_events:
            start_events[key].wait(timeout=2)
            continue_events[key].set()

        for t in threads:
            t.join()

        for key in ["key0", "key1", "key2", "key3", "key4"]:
            assert request_counts.get(key, 0) == 1

        assert len(adapter._flights) == 0


class TestRaceConditionRegression:
    """
    竞态回归测试：验证 RequestFlight + Condition 机制彻底解决
    "flight 被删后新建导致同 key 并发"的问题。

    测试场景：A在飞、B等待、A结束瞬间C进入
    验证：底层 send 只调用1次，所有线程返回同一响应
    """

    @pytest.fixture
    def adapter(self):
        return CacheAdapter(ttl=300)

    @pytest.fixture
    def sample_response(self):
        response = requests.Response()
        response.status_code = 200
        response._content = b"test response"
        response._content_consumed = True
        response.url = "http://test.com/api"
        return response

    def test_race_condition_a_flying_b_waiting_c_enters_at_a_end(self, adapter, sample_response):
        """
        复现场景：A在飞、B等待、A结束瞬间C进入
        
        控制流程：
        1. 线程 A 开始请求，设置 first_call_started，阻塞在 first_call_continue
        2. 线程 B 开始请求，发现已有 flight，等待
        3. 主线程确认 A 和 B 都已进入流程
        4. 设置 first_call_continue 让 A 继续
        5. 当 A 即将完成时，让 C 开始
        6. 验证：底层 send 只调用 1 次，所有线程返回同一响应
        
        关键：只走公开路径 CacheAdapter.send()，不直接调用内部方法
        """
        request_count = [0]
        count_lock = threading.Lock()
        
        first_call_started = threading.Event()
        first_call_continue = threading.Event()
        first_call_completing = threading.Event()
        
        def mock_send(request, **kwargs):
            with count_lock:
                request_count[0] += 1
                is_first = request_count[0] == 1
            
            if is_first:
                first_call_started.set()
                first_call_continue.wait(timeout=2)
                first_call_completing.set()
            
            return sample_response
        
        adapter._adapter.send = mock_send
        
        results = {}
        results_lock = threading.Lock()
        
        def make_request(thread_name):
            req = requests.Request(
                method="GET", url="http://test.com/api?key=race"
            ).prepare()
            result = adapter.send(req)
            with results_lock:
                results[thread_name] = result
        
        ta = threading.Thread(target=make_request, args=("A",))
        tb = threading.Thread(target=make_request, args=("B",))
        tc = threading.Thread(target=make_request, args=("C",))
        
        ta.start()
        
        first_call_started.wait(timeout=2)
        
        tb.start()
        
        import time
        time.sleep(0.005)
        
        first_call_continue.set()
        
        tc.start()
        
        first_call_completing.wait(timeout=2)
        
        ta.join()
        tb.join()
        tc.join()
        
        assert request_count[0] == 1, f"Expected 1 request, got {request_count[0]}"
        
        assert "A" in results
        assert "B" in results
        assert "C" in results
        
        assert results["A"].status_code == 200
        assert results["B"].status_code == 200
        assert results["C"].status_code == 200
        
        assert len(adapter._flights) == 0

    def test_race_condition_many_threads_at_boundary(self, adapter, sample_response):
        """
        压力测试：多个线程在 A 完成瞬间同时进入
        
        场景：
        - 1 个 leader 线程（A）执行真实请求
        - 9 个 follower 线程在不同时间点进入
        - 验证：所有 follower 都等待 leader，只触发 1 次真实请求
        """
        request_count = [0]
        count_lock = threading.Lock()
        
        leader_started = threading.Event()
        leader_continue = threading.Event()
        leader_completing = threading.Event()
        
        def mock_send(request, **kwargs):
            with count_lock:
                request_count[0] += 1
            
            leader_started.set()
            leader_continue.wait(timeout=2)
            leader_completing.set()
            return sample_response
        
        adapter._adapter.send = mock_send
        
        num_threads = 10
        results = [None] * num_threads
        results_lock = threading.Lock()
        
        release_followers = threading.Event()
        
        def make_request(index):
            if index != 0:
                release_followers.wait(timeout=2)
            
            req = requests.Request(
                method="GET", url="http://test.com/api?key=stress"
            ).prepare()
            result = adapter.send(req)
            with results_lock:
                results[index] = result
        
        threads = []
        for i in range(num_threads):
            t = threading.Thread(target=make_request, args=(i,))
            threads.append(t)
        
        threads[0].start()
        
        leader_started.wait(timeout=2)
        
        release_followers.set()
        
        for t in threads[1:]:
            t.start()
        
        leader_continue.set()
        
        for t in threads:
            t.join()
        
        assert request_count[0] == 1, f"Expected 1 request, got {request_count[0]}"
        
        for result in results:
            assert result is not None
            assert result.status_code == 200
        
        stats = adapter.stats()
        assert stats["hits"] == num_threads - 1
        assert stats["misses"] == 1
        
        assert len(adapter._flights) == 0

    def test_race_condition_flight_not_deleted_while_ref_count_positive(self, adapter, sample_response):
        """
        验证：只要 ref_count > 0，flight 就不会被删除
        
        这个测试直接验证 _get_flight/_put_flight 的行为，
        但不依赖它们来做并发测试（并发测试走公开 send() 路径）
        """
        key = "test_key"
        
        flight1 = adapter._get_flight(key)
        assert key in adapter._flights
        assert flight1.ref_count == 1
        
        flight2 = adapter._get_flight(key)
        assert flight2 is flight1
        assert flight1.ref_count == 2
        
        adapter._put_flight(key)
        assert key in adapter._flights
        assert flight1.ref_count == 1
        
        adapter._put_flight(key)
        assert key not in adapter._flights


class TestHighCardinalityConcurrency:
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
        request_counts = {}
        count_lock = threading.Lock()
        
        start_events = {}
        continue_events = {}
        
        num_unique_keys = 50
        for i in range(num_unique_keys):
            start_events[f"key{i}"] = threading.Event()
            continue_events[f"key{i}"] = threading.Event()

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

        requests_per_key = 10
        total_threads = num_unique_keys * requests_per_key
        
        results = [None] * total_threads

        def make_request(thread_idx):
            key_idx = thread_idx % num_unique_keys
            req = requests.Request(
                method="GET", url=f"http://test.com/api?key=key{key_idx}"
            ).prepare()
            results[thread_idx] = adapter.send(req)

        threads = []
        for i in range(total_threads):
            t = threading.Thread(target=make_request, args=(i,))
            threads.append(t)

        for t in threads:
            t.start()

        for key in start_events:
            start_events[key].wait(timeout=2)
            continue_events[key].set()

        for t in threads:
            t.join()

        assert len(request_counts) == num_unique_keys
        for key, count in request_counts.items():
            assert count == 1, f"Key {key} was requested {count} times, expected 1"

        stats = adapter.stats()
        expected_hits = total_threads - num_unique_keys
        assert stats["hits"] == expected_hits
        assert stats["misses"] == num_unique_keys

        assert len(adapter._flights) == 0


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
