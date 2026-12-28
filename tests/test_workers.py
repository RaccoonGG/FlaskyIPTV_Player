import threading
import unittest

from app.workers import BoundedExecutor, OrderedResultBuffer


class BoundedExecutorTests(unittest.TestCase):
    def test_rejects_tasks_after_worker_and_queue_capacity_is_full(self):
        gate = threading.Event()
        started = threading.Event()

        def block():
            started.set()
            gate.wait(2)

        pool = BoundedExecutor(max_workers=1, max_pending=1)
        try:
            first = pool.submit(block)
            self.assertIsNotNone(first)
            self.assertTrue(started.wait(1))
            second = pool.submit(lambda: "queued")
            self.assertIsNotNone(second)
            self.assertIsNone(pool.submit(lambda: "overflow"))
            gate.set()
            self.assertIsNone(first.result(timeout=1))
            self.assertEqual(second.result(timeout=1), "queued")
        finally:
            gate.set()
            pool.shutdown(wait=True)

    def test_shutdown_rejects_new_work(self):
        pool = BoundedExecutor(max_workers=1, max_pending=1)
        pool.shutdown(wait=True)
        self.assertIsNone(pool.submit(lambda: None))

    def test_releases_capacity_after_task_exception(self):
        pool = BoundedExecutor(max_workers=1, max_pending=0)
        try:
            future = pool.submit(lambda: (_ for _ in ()).throw(RuntimeError("expected")))
            with self.assertRaises(RuntimeError):
                future.result(timeout=1)
            self.assertIsNotNone(pool.submit(lambda: "recovered"))
        finally:
            pool.shutdown(wait=True)


if __name__ == "__main__":
    unittest.main()


class OrderedResultBufferTests(unittest.TestCase):
    def test_results_are_committed_in_issue_order(self):
        results = []
        ordered = OrderedResultBuffer(results.append)
        first = ordered.issue()
        second = ordered.issue()
        third = ordered.issue()

        self.assertTrue(ordered.complete(second, "second"))
        self.assertEqual(results, [])
        self.assertTrue(ordered.complete(first, "first"))
        self.assertEqual(results, ["first", "second"])
        self.assertTrue(ordered.complete(third, "third"))
        self.assertEqual(results, ["first", "second", "third"])

    def test_duplicate_or_old_completion_is_ignored(self):
        results = []
        ordered = OrderedResultBuffer(results.append)
        sequence = ordered.issue()
        self.assertTrue(ordered.complete(sequence, "once"))
        self.assertFalse(ordered.complete(sequence, "twice"))
        self.assertEqual(results, ["once"])
