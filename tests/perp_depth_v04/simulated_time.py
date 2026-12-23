"""Simulated time for the offline collector scenarios.

The loop clock advances only when nothing is ready to run, straight to the next timer. A frozen, slow or
coverage-instrumented runner therefore cannot make a healthy pair cross a short timeout, and the order of events is
the same on every machine. Offline fakes only: with a real socket or a thread, time would jump ahead of the answer.
"""
import asyncio
import functools
import selectors


class _Selector(selectors.DefaultSelector):
    now = 0.0

    def select(self, timeout=None):
        if timeout is None:
            raise RuntimeError("simulated time: nothing left to wait for (deadlock)")
        events = super().select(0)
        if not events:
            self.now += max(0.0, timeout)
        return events


class SimulatedLoop(asyncio.SelectorEventLoop):
    def __init__(self):
        self._simulated = _Selector()
        super().__init__(self._simulated)

    def time(self):
        return self._simulated.now


def simulated(test):
    """Run an async test on a SimulatedLoop. The result is a plain test, whatever the pytest-asyncio version."""
    @functools.wraps(test)
    def wrapper(*args, **kwargs):
        with asyncio.Runner(loop_factory=SimulatedLoop) as runner:
            return runner.run(test(*args, **kwargs))
    return wrapper
