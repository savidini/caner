import unittest

from utils.rate_limit import SlidingWindowRateLimiter


class SlidingWindowRateLimiterTests(unittest.TestCase):
    def test_blocks_after_limit_within_window(self):
        limiter = SlidingWindowRateLimiter(max_requests=2, window_seconds=60)
        self.assertTrue(limiter.allow("a", now=0))
        self.assertTrue(limiter.allow("a", now=1))
        self.assertFalse(limiter.allow("a", now=2))

    def test_allows_again_after_window_passes(self):
        limiter = SlidingWindowRateLimiter(max_requests=1, window_seconds=10)
        self.assertTrue(limiter.allow("a", now=0))
        self.assertFalse(limiter.allow("a", now=5))
        self.assertTrue(limiter.allow("a", now=10.5))

    def test_keys_are_independent(self):
        limiter = SlidingWindowRateLimiter(max_requests=1, window_seconds=60)
        self.assertTrue(limiter.allow("a", now=0))
        self.assertTrue(limiter.allow("b", now=0))
        self.assertFalse(limiter.allow("a", now=1))

    def test_tracked_keys_stay_bounded(self):
        limiter = SlidingWindowRateLimiter(max_requests=5, window_seconds=60, max_tracked_keys=4)
        for index in range(20):
            limiter.allow(f"client-{index}", now=index)
        self.assertLessEqual(len(limiter._hits), 4)


if __name__ == "__main__":
    unittest.main()
