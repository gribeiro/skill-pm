"""Wait for a test BoardServer's request threads before its temp dir goes.

``BoardServer`` runs each request in a daemon thread, which
``server_close()`` doesn't wait for. After sending its response a request
still runs the plugin hooks (``server._plugins_after_request``: flush
events, ``boot.sync()``, which with ``SYNC_INTERVAL = 0`` mounts and
unmounts plugins and opens the database). Under load that work can still
be running when the test's cleanup deletes the temp dir ("Directory not
empty") or, once the environment is restored, open the next test's
``PM_DB``.

``track(srv)`` before ``serve_forever``; ``join(threads)`` after
``shutdown()`` and ``server_close()``.
"""

import threading

JOIN_TIMEOUT = 30  # seconds; a request that never ends fails, not hangs


def track(srv):
    """Record every request thread ``srv`` starts; returns the list."""
    threads = []
    inner = srv.process_request_thread

    def tracked(request, client_address):
        threads.append(threading.current_thread())
        inner(request, client_address)
    srv.process_request_thread = tracked
    return threads


def join(threads, timeout=JOIN_TIMEOUT):
    """Wait for the recorded threads; the names of any still running."""
    for t in list(threads):
        t.join(timeout)
    return [t.name for t in threads if t.is_alive()]
