"""
Minimal Telegram Bot API client. Standard library only so it runs on Render free.

Setup:
  1. Talk to @BotFather on Telegram, /newbot, get a token.
  2. DM your new bot any message.
  3. Visit https://api.telegram.org/bot<TOKEN>/getUpdates and copy the chat.id.
  4. Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID env vars.
"""

import json
import urllib.error
import urllib.parse
import urllib.request


def send_message(token, chat_id, text, apply_url=None, timeout=10):
    """Send a Telegram message, optionally with an inline 'Apply now' button."""
    if not token or not chat_id:
        return False, "missing token or chat_id"

    api = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if apply_url:
        payload["reply_markup"] = {
            "inline_keyboard": [[{"text": "Open apply page", "url": apply_url}]]
        }

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        api, data=data, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="ignore")
            return True, body
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}: {e.read().decode('utf-8', errors='ignore')}"
    except (urllib.error.URLError, TimeoutError) as e:
        return False, f"Network error: {e}"
