import functools
import logging

from openpectus.test.util.console_app import ConsoleAppRunner, create_engine_arguments, create_engine_runner
from openpectus.test.util.aggregator_app import AggregatorConsoleApp, create_aggregator_runner


def flaky_test_repeat(repeats: int = 3):
    """Decorator that marks test as flaky.
    If applied, executes the test up to three times, marking it as failed only if it fails each time.
    Note, that use of this decorator is generally discouraged---tests should pass reliably when their assertions are upheld.
    Example usage
        @flaky_test_repeat()
        def test_feature_in_fragile_manner():
            self.assertTrue(...)
    """
    def decorator(f):
        @functools.wraps(f)
        def inner(*args, **kwargs):
            # Python 3 clears the exception upon leaving the `except` block
            # https://docs.python.org/3/reference/compound_stmts.html#the-try-statement
            preserved_exc = None
            for _ in range(repeats):
                try:
                    return f(*args, **kwargs)
                except AssertionError as exc:
                    preserved_exc = exc
                    logging.info("Test marked as flaky has failed: %s", exc)
            raise AssertionError("Flaky test has failed too many times") from preserved_exc
        return inner
    return decorator


__all__ = [
    'ConsoleAppRunner', 'create_engine_runner', 'create_engine_arguments',
    'AggregatorConsoleApp', 'create_aggregator_runner', 'flaky_test_repeat'
]
