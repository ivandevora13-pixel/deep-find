"""DeepFind local server."""

from __future__ import annotations

import os
import re
import secrets
import sqlite3
import threading
import time
import traceback
import uuid
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta
from typing import Any

from flask import Flask, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from deepfind import __version__
from deepfind.search import run_search

app = Flask(__name__)
app.config["JSON_SORT_KEYS"] = False

TRUST_PROXY = os.environ.get("DEEPFIND_TRUST_PROXY") == "1"
SIGNUP_DISABLED = os.environ.get("DEEPFIND_SIGNUP_DISABLED") == "1"
DB_PATH = os.environ.get(
    "DEEPFIND_DB",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "deepfind.db"),
)


def _secret_key() -> str:
    """Use DEEPFIND_SECRET, or persist a generated key next to the database.

    A stable key keeps sessions valid across restarts. On hosts with a
    persistent disk this means users stay signed in; on ephemeral hosts the
    file is recreated with the disk.
    """
    env_secret = os.environ.get("DEEPFIND_SECRET")
    if env_secret:
        return env_secret
    directory = os.path.dirname(DB_PATH) or "."
    path = os.path.join(directory, ".deepfind_secret")
    try:
        os.makedirs(directory, exist_ok=True)
        with open(path, "r", encoding="utf-8") as fh:
            value = fh.read().strip()
        if value:
            return value
    except FileNotFoundError:
        pass
    except OSError:
        return secrets.token_hex(32)
    value = secrets.token_hex(32)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        with open(path, "r", encoding="utf-8") as fh:
            existing = fh.read().strip()
        return existing or value
    except OSError:
        return value
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(value)
    return value


app.secret_key = _secret_key()
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("DEEPFIND_COOKIE_SECURE") == "1",
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
)

SEARCH_LIMIT = max(1, int(os.environ.get("DEEPFIND_SEARCH_LIMIT", "10")))
SEARCH_WINDOW = 600
LOGIN_LIMIT = max(1, int(os.environ.get("DEEPFIND_LOGIN_LIMIT", "8")))
LOGIN_WINDOW = 600
SIGNUP_LIMIT = max(1, int(os.environ.get("DEEPFIND_SIGNUP_LIMIT", "5")))
SIGNUP_WINDOW = 3600
POLL_LIMIT = max(60, int(os.environ.get("DEEPFIND_POLL_LIMIT", "1500")))
POLL_WINDOW = 300
HEALTH_LIMIT = 300
HEALTH_WINDOW = 60
MAX_ACTIVE_PER_USER = max(1, int(os.environ.get("DEEPFIND_MAX_ACTIVE", "2")))

MIN_PASSWORD_LENGTH = 8
EMAIL_RE = re.compile(r"^[^@\s]{1,128}@[^@\s]+\.[^@\s]{2,}$")

JOBS: dict[str, dict[str, Any]] = {}
JOBS_LOCK = threading.Lock()
EXECUTOR = ThreadPoolExecutor(max_workers=3, thread_name_prefix="deepfind")
MAX_JOBS = 40

ALLOWED_MODES = {"auto", "web", "code", "qa", "packages", "media"}


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def _init_db() -> None:
    directory = os.path.dirname(DB_PATH)
    if directory:
        os.makedirs(directory, exist_ok=True)
    with closing(_db()) as conn, conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL COLLATE NOCASE UNIQUE,
                password_hash TEXT NOT NULL,
                created_at REAL NOT NULL,
                last_login REAL
            )
            """
        )


_init_db()


def _find_user(email: str) -> sqlite3.Row | None:
    with closing(_db()) as conn:
        return conn.execute(
            "SELECT id, email, password_hash FROM users WHERE email = ?",
            (email,),
        ).fetchone()


def _create_user(email: str, password: str) -> int:
    with closing(_db()) as conn, conn:
        cursor = conn.execute(
            "INSERT INTO users (email, password_hash, created_at) VALUES (?, ?, ?)",
            (email, generate_password_hash(password), time.time()),
        )
        return int(cursor.lastrowid)


def _touch_user(user_id: int) -> None:
    with closing(_db()) as conn, conn:
        conn.execute("UPDATE users SET last_login = ? WHERE id = ?", (time.time(), user_id))


class RateLimiter:
    """Small in-memory sliding-window limiter.

    One worker only, matching the in-memory job store. Reset on restart.
    """

    def __init__(self) -> None:
        self._hits: dict[tuple[str, str], list[float]] = {}
        self._lock = threading.Lock()

    def check(self, bucket: str, key: str, limit: int, window: int) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - window
        with self._lock:
            hits = self._hits.setdefault((bucket, key), [])
            while hits and hits[0] <= cutoff:
                hits.pop(0)
            if len(hits) >= limit:
                retry = max(1, int(window - (now - hits[0])))
                return False, retry
            hits.append(now)
            if len(self._hits) > 5000:
                self._prune(now)
            return True, 0

    def _prune(self, now: float) -> None:
        stale = [key for key, hits in self._hits.items() if not hits or now - hits[-1] > 3600]
        for key in stale:
            self._hits.pop(key, None)


LIMITER = RateLimiter()


def client_ip() -> str:
    if TRUST_PROXY:
        forwarded = request.headers.get("CF-Connecting-IP") or request.headers.get("X-Forwarded-For", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.remote_addr or "unknown"


def _principal() -> str:
    user_id = session.get("uid")
    return f"user:{user_id}" if user_id is not None else f"ip:{client_ip()}"


def _safe_next(target: str | None) -> str:
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return url_for("index")


def _retry_after(bucket: str, limit: int, window: int, key: str | None = None) -> int:
    allowed, retry = LIMITER.check(bucket, key or client_ip(), limit, window)
    return 0 if allowed else retry


def _limit_response(retry: int, message: str | None = None):
    payload = {
        "error": message or f"Too many requests. Try again in {retry} seconds.",
        "retry_after": retry,
    }
    response = jsonify(payload)
    response.status_code = 429
    response.headers["Retry-After"] = str(retry)
    return response


def _active_jobs_for(owner: str) -> int:
    with JOBS_LOCK:
        return sum(
            1
            for job in JOBS.values()
            if job["status"] == "running" and job.get("owner") == owner
        )


@app.before_request
def _require_auth():
    if request.endpoint in {"login", "signup", "health", "static"} or request.path.startswith("/static/"):
        return None
    if session.get("uid") is not None:
        return None
    if request.path.startswith("/api/"):
        return jsonify({"error": "Authentication required.", "code": "auth_required"}), 401
    target = request.full_path.rstrip("?")
    return redirect(url_for("login", next=target))


def _prune_jobs() -> None:
    with JOBS_LOCK:
        if len(JOBS) <= MAX_JOBS:
            return
        finished = [
            (job_id, job)
            for job_id, job in JOBS.items()
            if job["status"] in {"done", "error"}
        ]
        finished.sort(key=lambda pair: pair[1]["created"])
        for job_id, _ in finished[: len(JOBS) - MAX_JOBS]:
            JOBS.pop(job_id, None)


def _emit_for(job: dict[str, Any]):
    def emit(kind: str, data: dict[str, Any]) -> None:
        with JOBS_LOCK:
            if kind == "log":
                job["logs"].append(
                    {
                        "t": round(time.time() - job["created"], 1),
                        "message": str(data.get("message", ""))[:400],
                        "level": data.get("level", "info"),
                    }
                )
                if len(job["logs"]) > 300:
                    del job["logs"][: len(job["logs"]) - 300]
            elif kind == "progress":
                job["progress"] = max(job["progress"], int(data.get("progress", 0)))
                job["stage"] = str(data.get("stage", ""))[:120]
            elif kind == "stats":
                job["live_stats"] = dict(data)

    return emit


def _worker(job_id: str, payload: dict[str, Any]) -> None:
    with JOBS_LOCK:
        job = JOBS.get(job_id)
    if not job:
        return
    emit = _emit_for(job)
    try:
        result = run_search(payload, emit)
        with JOBS_LOCK:
            job["status"] = "done"
            job["result"] = result
            job["progress"] = 100
            job["stage"] = "Done"
            job["elapsed"] = round(time.time() - job["created"], 1)
    except Exception as exc:  # noqa: BLE001 - report failures to the UI
        traceback.print_exc()
        with JOBS_LOCK:
            job["status"] = "error"
            job["error"] = f"{type(exc).__name__}: {exc}"
            job["stage"] = "Something went wrong"
            job["elapsed"] = round(time.time() - job["created"], 1)
        emit("log", {"message": f"Search failed: {type(exc).__name__}", "level": "error"})


@app.get("/")
def index():
    return render_template(
        "index.html",
        version=__version__,
        user_email=session.get("email", ""),
    )


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("uid") is not None:
        return redirect(_safe_next(request.args.get("next")))

    target = _safe_next(request.args.get("next") or request.form.get("next"))
    error = ""
    email = ""
    status = 200

    if request.method == "POST":
        retry = _retry_after("login", LOGIN_LIMIT, LOGIN_WINDOW)
        if retry:
            error = f"Too many attempts. Try again in {retry} seconds."
            status = 429
        else:
            email = str(request.form.get("email") or "").strip().lower()[:254]
            password = str(request.form.get("password") or "")
            user = _find_user(email) if email else None
            if user and check_password_hash(user["password_hash"], password):
                session.clear()
                session["uid"] = int(user["id"])
                session["email"] = user["email"]
                session.permanent = True
                _touch_user(int(user["id"]))
                return redirect(target)
            error = "Email or password is incorrect."
            status = 401

    return render_template(
        "login.html",
        mode="login",
        version=__version__,
        error=error,
        email=email,
        next=target,
        signup_disabled=SIGNUP_DISABLED,
    ), status


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if session.get("uid") is not None:
        return redirect(url_for("index"))

    target = _safe_next(request.args.get("next") or request.form.get("next"))
    error = ""
    email = ""
    status = 200

    if SIGNUP_DISABLED:
        error = "Registration is closed on this instance."
        status = 403
    elif request.method == "POST":
        retry = _retry_after("signup", SIGNUP_LIMIT, SIGNUP_WINDOW)
        if retry:
            error = f"Too many sign-up attempts. Try again in {retry} seconds."
            status = 429
        else:
            email = str(request.form.get("email") or "").strip().lower()[:254]
            password = str(request.form.get("password") or "")
            confirm = str(request.form.get("confirm") or "")

            if not EMAIL_RE.match(email):
                error = "Enter a valid email address."
                status = 400
            elif len(password) < MIN_PASSWORD_LENGTH:
                error = f"Use at least {MIN_PASSWORD_LENGTH} characters for the password."
                status = 400
            elif len(password) > 200:
                error = "That password is too long."
                status = 400
            elif password != confirm:
                error = "The two passwords do not match."
                status = 400
            else:
                try:
                    user_id = _create_user(email, password)
                except sqlite3.IntegrityError:
                    error = "An account with that email already exists."
                    status = 409
                else:
                    session.clear()
                    session["uid"] = user_id
                    session["email"] = email
                    session.permanent = True
                    _touch_user(user_id)
                    return redirect(target)

    return render_template(
        "login.html",
        mode="signup",
        version=__version__,
        error=error,
        email=email,
        next=target,
        signup_disabled=SIGNUP_DISABLED,
    ), status


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.get("/api/health")
def health():
    retry = _retry_after("health", HEALTH_LIMIT, HEALTH_WINDOW)
    if retry:
        return _limit_response(retry)
    return jsonify({"ok": True, "version": __version__, "time": int(time.time())})


@app.post("/api/search")
def start_search():
    owner = _principal()
    retry = _retry_after("search", SEARCH_LIMIT, SEARCH_WINDOW, key=owner)
    if retry:
        return _limit_response(retry, f"Search limit reached. Try again in {retry} seconds.")

    if _active_jobs_for(owner) >= MAX_ACTIVE_PER_USER:
        return _limit_response(30, "You already have the maximum number of searches running.")

    data = request.get_json(silent=True) or {}

    query = str(data.get("query") or "").strip()
    if len(query) < 2:
        return jsonify({"error": "Enter at least two characters to search for."}), 400
    if len(query) > 400:
        query = query[:400]

    mode = str(data.get("mode") or "auto").lower()
    if mode not in ALLOWED_MODES:
        mode = "auto"

    def _int(value: Any, default: int) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    def _domains(value: Any) -> list[str]:
        if isinstance(value, str):
            parts = value.replace(",", "\n").splitlines()
        elif isinstance(value, list):
            parts = [str(v) for v in value]
        else:
            parts = []
        return [p.strip() for p in parts if p.strip()][:8]

    payload = {
        "query": query,
        "mode": mode,
        "exact": bool(data.get("exact")),
        "rounds": max(1, min(5, _int(data.get("rounds"), 3))),
        "budget": max(15, min(120, _int(data.get("budget"), 45))),
        "include": _domains(data.get("include")),
        "exclude": _domains(data.get("exclude")),
    }

    job_id = uuid.uuid4().hex[:12]
    with JOBS_LOCK:
        JOBS[job_id] = {
            "id": job_id,
            "created": time.time(),
            "status": "running",
            "progress": 2,
            "stage": "Queued",
            "logs": [],
            "result": None,
            "error": None,
            "query": query,
            "elapsed": 0,
            "live_stats": None,
            "owner": owner,
        }
    _prune_jobs()
    EXECUTOR.submit(_worker, job_id, payload)
    return jsonify({"id": job_id, "query": query, "mode": mode}), 202


@app.get("/api/job/<job_id>")
def job_status(job_id: str):
    owner = _principal()
    retry = _retry_after("poll", POLL_LIMIT, POLL_WINDOW, key=owner)
    if retry:
        return _limit_response(retry)
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job or job.get("owner") != owner:
            return jsonify({"error": "Unknown search job."}), 404
        snapshot = {
            "id": job["id"],
            "status": job["status"],
            "progress": job["progress"],
            "stage": job["stage"],
            "logs": list(job["logs"]),
            "result": job["result"],
            "error": job["error"],
            "query": job["query"],
            "elapsed": job["elapsed"] or round(time.time() - job["created"], 1),
            "live_stats": job.get("live_stats"),
        }
    return jsonify(snapshot)


def _open_browser(port: int) -> None:
    time.sleep(1.2)
    try:
        webbrowser.open(f"http://127.0.0.1:{port}")
    except Exception:
        pass


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "7860"))
    host = os.environ.get("HOST", "127.0.0.1")
    debug = os.environ.get("DEEPFIND_DEBUG") == "1"
    if os.environ.get("DEEPFIND_NO_BROWSER") != "1":
        threading.Thread(target=_open_browser, args=(port,), daemon=True).start()
    access = "accounts required" if not SIGNUP_DISABLED else "accounts required, sign-up closed"
    print(f"\n  DeepFind {__version__} -> http://{host}:{port}")
    print(f"  Access: {access}")
    print(f"  User DB: {DB_PATH}\n")
    app.run(host=host, port=port, debug=debug, use_reloader=False, threaded=True)
