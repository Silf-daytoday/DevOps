"""Keep a fresh Prometheus directory for each Gunicorn master."""

import os
import shutil
import tempfile

from gunicorn.glogging import Logger

master_pid = os.getpid()
metrics_directory = tempfile.mkdtemp(prefix="devops-metrics-")
os.environ["PROMETHEUS_MULTIPROC_DIR"] = metrics_directory


class RequestLogger(Logger):
    def access(self, resp, req, environ, request_time):
        # Flask logs the matched route and omits the raw HTTP request line.
        return None


logger_class = RequestLogger


def child_exit(server, worker):
    from prometheus_client import multiprocess

    multiprocess.mark_process_dead(worker.pid)


def on_exit(server):
    if os.getpid() == master_pid:
        shutil.rmtree(metrics_directory, ignore_errors=True)
