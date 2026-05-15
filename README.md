# Job-bot cloud service

Tiny Flask app deployed on Render free. It sits between the local Selenium bot
and your phone:

```
 [bot.py on your PC]  ── job discovered ──▶  [Render: this app]  ── DM ──▶  [Telegram]
                      ◀── retry request ──                       ◀─ click ─┘
```

## 1. Create the Telegram bot

1. In Telegram, message **@BotFather** → `/newbot` → follow prompts. Copy the
   bot token (looks like `1234567890:ABCdef...`).
2. Open a chat with your new bot, send it any message (`/start` is fine).
3. Visit `https://api.telegram.org/bot<TOKEN>/getUpdates` in your browser.
   Find `"chat":{"id": <NUMBER>, ...}` and copy the chat id.

## 2. Deploy to Render

1. Push this repo to GitHub (the whole folder, but Render only uses `cloud/`).
2. In Render dashboard → **New +** → **Blueprint** → pick this repo. It'll
   detect `cloud/render.yaml`.
3. Render will auto-generate `SHARED_SECRET`. You need to fill in:
   - `TELEGRAM_BOT_TOKEN` — from step 1
   - `TELEGRAM_CHAT_ID` — from step 1
   - `PUBLIC_BASE_URL` — leave blank for the first deploy, then come back and
     set it to your Render URL (e.g. `https://job-bot-cloud.onrender.com`)
4. Click **Deploy**.
5. Once live, hit `https://<your-render-url>/` — should return a JSON status.

## 3. Configure the local bot

Copy two values into `config.json` at the repo root:

```json
"cloud_base_url": "https://job-bot-cloud.onrender.com",
"cloud_shared_secret": "<the SHARED_SECRET Render generated>"
```

You can read the generated secret from Render dashboard → your service →
**Environment** tab.

## 4. Run

```
python bot.py
```

When the bot finds a new job, you'll get a Telegram message with an
**Open apply page** button. Tap → review → tap **Trigger application** →
the local bot retries the apply on its next loop iteration.

## Endpoints

| Method | Path                       | Auth         | Purpose                          |
|--------|----------------------------|--------------|----------------------------------|
| GET    | `/`                        | none         | Status JSON                      |
| POST   | `/api/jobs`                | shared secret| Local bot reports new job        |
| GET    | `/api/queue`               | shared secret| Local bot polls for retries      |
| POST   | `/api/queue/<slug>/ack`    | shared secret| Local bot acknowledges work      |
| POST   | `/api/queue/<slug>/done`   | shared secret| Local bot reports result         |
| GET    | `/apply/<slug>`            | slug         | Mobile-friendly job page         |
| POST   | `/apply/<slug>`            | slug         | Queue this job for retry         |

## Notes

- **State is in-memory.** Render free wipes everything on restart. Jobs older
  than the last restart 404. This is fine: Telegram messages persist, the
  local bot keeps its own `seen_jobs.json`, and retries are short-lived anyway.
- **Free tier sleeps after 15 min idle** — the first call after a sleep takes
  ~30s. Cloud → Telegram is async to the user, so this only affects retry
  polling. The local bot will just retry on the next loop.
- **Single gunicorn worker** required because state is in-memory.
