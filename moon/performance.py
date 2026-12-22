import logging
from contextlib import contextmanager
from time import perf_counter


LOG = logging.getLogger("moon.interrupt.performance")


def elapsed_ms(started):
    return (perf_counter() - started) * 1000


@contextmanager
def measure(operation, model):
    started = perf_counter()
    outcome = "ok"
    try:
        yield
    except InterruptedError:
        outcome = "cancelled"
        raise
    except Exception:
        outcome = "error"
        raise
    finally:
        LOG.info("%s model=%s duration_ms=%.1f outcome=%s", operation, model, elapsed_ms(started), outcome)
