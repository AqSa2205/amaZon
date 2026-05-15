"""
Job-bot cloud service.

Receives discovered jobs from the local Selenium bot, sends Telegram
notifications with a click-to-apply link, and queues retry requests
for the local bot to pick up.

Deployed on Render free tier. State is in-memory (Render free wipes
disk on restart anyway) so use a single gunicorn worker:
    gunicorn -w 1 -b 0.0.0.0:$PORT app:app
"""

import os
import secrets
import threading
import time
from datetime import datetime, timezone

from flask import Flask, abort, jsonify, render_template_string, request

from telegram_notify import send_message

app = Flask(__name__)

# ── Config from env ─────────────────────────────────────────────────────────

SHARED_SECRET = os.environ.get("SHARED_SECRET", "")
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "")  # e.g. https://yourapp.onrender.com

# ── State (in-memory) ───────────────────────────────────────────────────────

_lock = threading.Lock()
_jobs = {}  # slug -> {id, title, full_text, status, discovered_at, ...}

# Job lifecycle states:
#   "notified"      — auto-apply ran (success or fail), Telegram sent
#   "queued"        — user clicked /apply, local bot should retry
#   "in_progress"   — local bot picked it up
#   "done"          — finished (success or fail; see `result`)


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def _require_secret():
    if not SHARED_SECRET:
        abort(500, "Server not configured: SHARED_SECRET missing")
    token = request.headers.get("X-Bot-Token", "")
    if not secrets.compare_digest(token, SHARED_SECRET):
        abort(401)


# ── Endpoints called by the local bot ───────────────────────────────────────


@app.post("/api/jobs")
def report_job():
    """Local bot reports a discovered job. We send a Telegram notification."""
    _require_secret()
    data = request.get_json(force=True, silent=True) or {}
    job_id = data.get("id")
    title = data.get("title", "Unknown")
    full_text = data.get("full_text", "")
    auto_status = data.get("auto_apply_status", "unknown")  # "success" | "failed" | "skipped"

    if not job_id:
        return jsonify(error="missing job id"), 400

    slug = secrets.token_urlsafe(8)
    apply_url = f"{PUBLIC_BASE_URL}/apply/{slug}" if PUBLIC_BASE_URL else f"/apply/{slug}"

    with _lock:
        _jobs[slug] = {
            "slug": slug,
            "id": job_id,
            "title": title,
            "full_text": full_text,
            "auto_apply_status": auto_status,
            "status": "notified",
            "discovered_at": _now_iso(),
            "result": None,
            "result_at": None,
        }

    icon = {"success": "[OK]", "failed": "[FAIL]", "skipped": "[SKIP]"}.get(auto_status, "[NEW]")
    verb = {
        "success": "Auto-applied",
        "failed": "Auto-apply FAILED",
        "skipped": "Auto-apply skipped",
    }.get(auto_status, "Job found")

    text = (
        f"<b>{icon} {verb}</b>\n"
        f"<b>{_escape(title)}</b>\n\n"
        f"<code>{_escape(full_text[:300])}</code>\n\n"
        f"Tap below to manually trigger / retry this application."
    )
    ok, info = send_message(TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, text, apply_url=apply_url)
    if not ok:
        app.logger.warning("Telegram send failed: %s", info)

    return jsonify(slug=slug, apply_url=apply_url, telegram_sent=ok)


@app.get("/api/queue")
def queue():
    """Local bot polls this for click-to-apply requests."""
    _require_secret()
    with _lock:
        pending = [j for j in _jobs.values() if j["status"] == "queued"]
    return jsonify(jobs=pending)


@app.post("/api/queue/<slug>/ack")
def ack(slug):
    """Local bot acknowledges it's working on a queued job."""
    _require_secret()
    with _lock:
        job = _jobs.get(slug)
        if not job:
            return jsonify(error="not found"), 404
        if job["status"] != "queued":
            return jsonify(error=f"bad state: {job['status']}"), 409
        job["status"] = "in_progress"
    return jsonify(ok=True)


@app.post("/api/queue/<slug>/done")
def done(slug):
    """Local bot reports the final result of a click-to-apply."""
    _require_secret()
    data = request.get_json(force=True, silent=True) or {}
    ok = bool(data.get("ok", False))
    detail = data.get("detail", "")

    with _lock:
        job = _jobs.get(slug)
        if not job:
            return jsonify(error="not found"), 404
        job["status"] = "done"
        job["result"] = "success" if ok else "failed"
        job["result_at"] = _now_iso()

    title = job.get("title", "(job)")
    icon = "[OK]" if ok else "[FAIL]"
    msg = f"{icon} Retry result for <b>{_escape(title)}</b>: {'success' if ok else 'failed'}"
    if detail:
        msg += f"\n<code>{_escape(detail[:300])}</code>"
    send_message(TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, msg)
    return jsonify(ok=True)


# ── Public endpoints (no auth — slug is the secret) ─────────────────────────


_APPLY_PAGE = """<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Apply: {{ job.title }}</title>
<style>
  body { font-family: -apple-system, system-ui, sans-serif; background:#f4f6fb;
         margin:0; padding:24px; color:#222; }
  .card { background:#fff; border-radius:14px; padding:20px; margin-bottom:16px;
          box-shadow:0 1px 3px rgba(0,0,0,.06); }
  h1 { font-size:18px; margin:0 0 12px; }
  .pill { display:inline-block; padding:4px 10px; border-radius:999px;
          font-size:12px; font-weight:600; }
  .pill.ok    { background:#e6f4ea; color:#137333; }
  .pill.fail  { background:#fce8e6; color:#a50e0e; }
  .pill.queue { background:#fef7e0; color:#7a5d00; }
  .pill.done  { background:#e8eaed; color:#3c4043; }
  pre { white-space:pre-wrap; word-wrap:break-word; background:#f8f9fa;
        padding:12px; border-radius:8px; font-size:13px; margin:0; }
  button { background:#ff9900; color:#111; border:0; border-radius:10px;
           padding:14px 22px; font-size:16px; font-weight:700; width:100%;
           cursor:pointer; }
  button:disabled { background:#ddd; color:#888; cursor:not-allowed; }
  .small { font-size:13px; color:#666; margin-top:8px; }
</style></head>
<body>
  <div class="card">
    <h1>{{ job.title }}</h1>
    {% if job.status == 'notified' %}
      <span class="pill {{ 'ok' if job.auto_apply_status == 'success'
                            else 'fail' if job.auto_apply_status == 'failed'
                            else 'queue' }}">
        Auto-apply: {{ job.auto_apply_status }}
      </span>
    {% elif job.status == 'queued' %}
      <span class="pill queue">Queued for retry</span>
    {% elif job.status == 'in_progress' %}
      <span class="pill queue">Retrying now...</span>
    {% else %}
      <span class="pill done">{{ job.result or 'done' }}</span>
    {% endif %}
    <p class="small">Discovered {{ job.discovered_at }}</p>
  </div>

  <div class="card">
    <h1>Job details</h1>
    <pre>{{ job.full_text }}</pre>
  </div>

  <div class="card">
    <form method="post">
      <button type="submit"
        {% if job.status in ['queued', 'in_progress'] %}disabled{% endif %}>
        {% if job.status == 'queued' %}Waiting for bot...
        {% elif job.status == 'in_progress' %}Bot is applying...
        {% elif job.auto_apply_status == 'success' %}Apply again
        {% else %}Trigger application{% endif %}
      </button>
    </form>
    <p class="small">
      This tells the local bot to navigate to this job and submit the form.
      The bot must be running on your PC for the retry to fire.
    </p>
  </div>
</body></html>
"""


@app.get("/apply/<slug>")
def apply_get(slug):
    with _lock:
        job = _jobs.get(slug)
    if not job:
        return "Job not found or expired.", 404
    return render_template_string(_APPLY_PAGE, job=job)


@app.post("/apply/<slug>")
def apply_post(slug):
    with _lock:
        job = _jobs.get(slug)
        if not job:
            return "Job not found or expired.", 404
        if job["status"] in ("queued", "in_progress"):
            return render_template_string(_APPLY_PAGE, job=job)
        job["status"] = "queued"
        job["result"] = None
    return render_template_string(_APPLY_PAGE, job=job)


@app.get("/")
def index():
    with _lock:
        counts = {}
        for j in _jobs.values():
            counts[j["status"]] = counts.get(j["status"], 0) + 1
        recent = sorted(_jobs.values(), key=lambda j: j["discovered_at"], reverse=True)[:10]
    return jsonify(
        ok=True,
        configured={
            "shared_secret": bool(SHARED_SECRET),
            "telegram": bool(TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID),
            "public_base_url": PUBLIC_BASE_URL or None,
        },
        counts=counts,
        recent=[{"slug": j["slug"], "title": j["title"], "status": j["status"]} for j in recent],
    )


# ── Helpers ─────────────────────────────────────────────────────────────────


def _escape(s):
    if not s:
        return ""
    return (
        s.replace("&", "&amp;")
         .replace("<", "&lt;")
         .replace(">", "&gt;")
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
