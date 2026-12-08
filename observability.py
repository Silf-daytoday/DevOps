"""Structured request logs and bounded metrics for Flask and Gunicorn."""

import json
import logging
import os
from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

from flask import Flask, Response, g, has_request_context, request
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
    multiprocess,
)

LOGGER = logging.getLogger("devops.events")
REGISTRY = CollectorRegistry()
REQUESTS = Counter(
    "devops_http_requests",
    "Completed HTTP requests",
    ("method", "route", "status"),
    registry=REGISTRY,
)
DURATION = Histogram(
    "devops_http_request_duration_seconds",
    "HTTP response time",
    ("method", "route"),
    registry=REGISTRY,
)
GRADES = Counter("devops_grades_created", "Grades committed to PostgreSQL", registry=REGISTRY)
Gauge(
    "devops_app_running",
    "Application worker exporting metrics",
    multiprocess_mode="livemax",
    registry=REGISTRY,
).set(1)


def event(level, event_type, result, **fields):
    log = {
        "timestamp": datetime.now(UTC).isoformat(),
        "level": logging.getLevelName(level),
        "event": event_type,
        "result": result,
        "request_id": None,
        "route": None,
        **fields,
    }
    if has_request_context():
        log["request_id"] = getattr(g, "request_id", None)
        log["route"] = request.url_rule.rule if request.url_rule else "<unmatched>"
    LOGGER.log(level, json.dumps(log, ensure_ascii=False))


class ObservableFlask(Flask):
    def log_exception(self, exc_info):
        error_type = type(exc_info[1]).__name__
        event(logging.ERROR, "application_error", "failed", error_type=error_type)


def install(app):
    @app.before_request
    def start_request():
        g.request_id = uuid4().hex
        g.request_started = perf_counter()

    @app.after_request
    def finish_request(response):
        response.headers["X-Request-ID"] = g.request_id
        route = request.url_rule.rule if request.url_rule else "<unmatched>"
        if route == "/metrics":
            return response
        method = request.method if request.method in {"GET", "HEAD", "POST", "OPTIONS"} else "OTHER"
        status = response.status_code
        elapsed = perf_counter() - g.request_started
        REQUESTS.labels(method, route, str(status)).inc()
        DURATION.labels(method, route).observe(elapsed)
        level = logging.ERROR if status >= 500 else logging.INFO
        event(
            level,
            "http_request",
            "failed" if status >= 400 else "ok",
            method=method,
            status=status,
            duration_ms=round(elapsed * 1000, 3),
        )
        return response

    @app.get("/metrics")
    def metrics():
        registry = REGISTRY
        if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
            registry = CollectorRegistry()
            multiprocess.MultiProcessCollector(registry)
        return Response(generate_latest(registry), content_type=CONTENT_TYPE_LATEST)
