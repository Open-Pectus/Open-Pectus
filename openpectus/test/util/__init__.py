import functools
import logging

from openpectus.test.util.console_app import ConsoleAppRunner, create_engine_arguments, create_engine_runner
from openpectus.test.util.aggregator_app import AggregatorConsoleApp, create_aggregator_runner


def flaky_test_repeat(retries: int = 3):
    """Decorator that marks test as flaky and retries it.

    If applied, executes the test up to `retries` times, marking it as failed only if it fails each time.
    Note, that use of this decorator is generally discouraged - tests should pass reliably when their assertions are upheld.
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
            preserved_exc: Exception | None = None
            test_name = f.__qualname__
            for attempt in range(retries):
                try:
                    if attempt > 0:
                        logging.warning(f"Flaky test '{test_name}' retry - attempt {(attempt+1)}/{retries}")
                    test_result = f(*args, **kwargs)
                    logging.info(f"Flaky test '{test_name}' succeeded in attempt {(attempt+1)}/{retries}")
                    return test_result
                except AssertionError as ae:
                    preserved_exc = ae
                    logging.warning(f"Flaky test '{test_name}' failed with assertion error: {ae}")
                except Exception as ex:
                    preserved_exc = ex
                    logging.warning(f"Flaky test '{test_name}' errored with exception: {ex}")

            logging.error(f"Flaky test '{test_name}' has failed too many times ({retries=}) - giving up")
            if preserved_exc is not None:
                raise preserved_exc
            else:
                raise AssertionError(f"Flaky test '{test_name}' failed - no exception details available")
        return inner
    return decorator


__all__ = [
    'ConsoleAppRunner', 'create_engine_runner', 'create_engine_arguments',
    'AggregatorConsoleApp', 'create_aggregator_runner', 'flaky_test_repeat'
]
