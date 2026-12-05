"""Gunicorn config for public hosting.

DeepFind keeps search jobs and rate-limit counters in process memory, so it
must run as a single worker. Threads handle concurrent requests and polling.
"""
import os

bind = f"0.0.0.0:{os.environ.get('PORT', '7860')}"
workers = 1
worker_class = "gthread"
threads = int(os.environ.get("WEB_THREADS", "8"))
timeout = 300
graceful_timeout = 30
keepalive = 5
accesslog = "-"
errorlog = "-"
loglevel = "info"
