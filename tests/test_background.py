"""Фоновий виконавець: довга робота не займає цикл подій."""
import threading
import time
import unittest

from prescriptions.adapters.gui.background import BackgroundRunner


class FakeEventLoop:
    """Замість ``widget.after``: заплановане виконується, лише коли тест прокручує цикл."""

    def __init__(self):
        self.scheduled = []

    def after(self, delay_ms, callback):
        self.scheduled.append(callback)

    def run_pending(self):
        callbacks, self.scheduled = self.scheduled, []
        for callback in callbacks:
            callback()

    def run_until(self, condition, timeout=2.0):
        deadline = time.monotonic() + timeout
        while not condition():
            if time.monotonic() > deadline:
                raise AssertionError("цикл подій не дочекався результату")
            self.run_pending()
            time.sleep(0.002)


class BackgroundRunnerTest(unittest.TestCase):
    def setUp(self):
        self.loop = FakeEventLoop()
        self.runner = BackgroundRunner(self.loop.after)
        self.results = []
        self.errors = []

    def submit(self, work):
        self.runner.submit(work, on_done=self.results.append, on_error=self.errors.append)

    def test_submit_returns_while_work_is_still_running(self):
        gate = threading.Event()
        self.addCleanup(gate.set)

        def slow_work():
            gate.wait(5)
            return "готово"

        self.submit(slow_work)

        self.assertTrue(self.runner.busy)
        self.assertEqual(self.results, [])
        gate.set()
        self.loop.run_until(lambda: self.results)
        self.assertEqual(self.results, ["готово"])

    def test_result_is_delivered_in_the_event_loop_thread(self):
        threads = {}

        def work():
            threads["work"] = threading.current_thread()
            return 42

        def on_done(result):
            threads["callback"] = threading.current_thread()
            self.results.append(result)

        self.runner.submit(work, on_done=on_done, on_error=self.errors.append)
        self.loop.run_until(lambda: self.results)

        self.assertEqual(self.results, [42])
        self.assertIs(threads["callback"], threading.current_thread())
        self.assertIsNot(threads["work"], threading.current_thread())

    def test_error_is_delivered_to_error_callback(self):
        failure = ValueError("файл пошкоджено")

        def work():
            raise failure

        self.submit(work)
        self.loop.run_until(lambda: self.errors)

        self.assertEqual(self.errors, [failure])
        self.assertEqual(self.results, [])
        self.assertFalse(self.runner.busy)

    def test_idle_runner_stops_polling(self):
        self.submit(lambda: "готово")
        self.loop.run_until(lambda: self.results)
        self.loop.run_pending()

        self.assertFalse(self.runner.busy)
        self.assertEqual(self.loop.scheduled, [])

    def test_every_submitted_job_is_delivered(self):
        for number in (1, 2, 3):
            self.submit(lambda number=number: number * 10)

        self.loop.run_until(lambda: len(self.results) == 3)

        self.assertEqual(sorted(self.results), [10, 20, 30])
        self.assertFalse(self.runner.busy)

    def test_callback_may_submit_the_next_job(self):
        def chain(result):
            self.results.append(result)
            if result == "перша":
                self.runner.submit(lambda: "друга", on_done=chain, on_error=self.errors.append)

        self.runner.submit(lambda: "перша", on_done=chain, on_error=self.errors.append)
        self.loop.run_until(lambda: len(self.results) == 2)

        self.assertEqual(self.results, ["перша", "друга"])

    def test_failing_callback_does_not_stop_delivery_of_other_jobs(self):
        gate = threading.Event()
        self.addCleanup(gate.set)

        def broken_callback(result):
            raise RuntimeError("помилка в обробнику результату")

        self.runner.submit(lambda: "перша", on_done=broken_callback, on_error=self.errors.append)
        self.submit(lambda: gate.wait(5) and "друга")
        with self.assertRaises(RuntimeError):
            self.loop.run_until(lambda: False)

        gate.set()
        self.loop.run_until(lambda: self.results)

        self.assertEqual(self.results, ["друга"])
        self.assertFalse(self.runner.busy)


if __name__ == "__main__":
    unittest.main()
