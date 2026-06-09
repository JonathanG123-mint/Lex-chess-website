# George — Personal Academic Assistant

George is a fully automated personal assistant that scrapes your academic
data sources every morning, reasons about your priorities using Claude, and
delivers a plain-English daily briefing to Telegram and a local markdown file.

---

## Quick Start

```bash
cd george
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium          # for Blackboard
cp .env.example .env                 # fill in your credentials
```

---

## Step-by-Step Setup

### 1. Canvas API Token

1. Log into your Canvas instance
2. **Account** → **Settings** → scroll to **Approved Integrations**
3. Click **New Access Token** → give it a name (e.g. "George") → **Generate Token**
4. Copy the token into `.env` as `CANVAS_API_TOKEN`
5. Set `CANVAS_BASE_URL` to your institution's Canvas URL
   (e.g. `https://northcentralstate.instructure.com`)

### 2. Blackboard + Duo Mobile (first-time setup)

Blackboard uses Duo Mobile push authentication which can't be automated
programmatically. George handles this by saving your browser session after
a one-time manual login:

```bash
python main.py --setup-blackboard
```

A Chromium window will open. Log in normally and approve the Duo push on
your phone. Once you can see the Blackboard dashboard, return to the terminal
and press **Enter**. George saves the session cookies.

On subsequent runs George reuses those cookies automatically. When they expire
(typically every 30–90 days) George sends you a Telegram alert and you re-run
`--setup-blackboard`.

### 3. Google Calendar & Gmail

**Create a Google Cloud project:**

1. Go to [console.cloud.google.com](https://console.cloud.google.com)
2. Create a new project (e.g. "George Assistant")
3. Enable these APIs:
   - **Google Calendar API**
   - **Gmail API**
4. Go to **APIs & Services → Credentials**
5. **Create Credentials → OAuth 2.0 Client ID**
   - Application type: **Desktop App**
6. Download the JSON file and save it as `george/credentials.json`

**First auth:**

The first time you run `python main.py` a browser window will open asking
you to authorise George to read your Calendar and Gmail. After you approve,
the token is saved to `george/token.json` and refreshed automatically
on every subsequent run.

### 4. Anthropic API Key

1. Go to [console.anthropic.com](https://console.anthropic.com)
2. **API Keys → Create Key**
3. Copy it into `.env` as `ANTHROPIC_API_KEY`

The default model is `claude-opus-4-8`. You can change it in `.env` via
`CLAUDE_MODEL`. See the [Anthropic docs](https://docs.anthropic.com/en/docs/about-claude/models)
for current model IDs.

### 5. Telegram Bot

1. Open Telegram and search for **@BotFather**
2. Send `/newbot` and follow the prompts
3. Copy the API token into `.env` as `TELEGRAM_BOT_TOKEN`
4. Message **@userinfobot** in Telegram to get your personal chat ID
5. Set `TELEGRAM_CHAT_ID` in `.env`

Test the connection:

```bash
python main.py --test-telegram
```

---

## Running George

### Run once now

```bash
python main.py
```

### Run on a schedule (blocks, runs at 8 AM daily)

```bash
python main.py --schedule
```

### Install as a system cron job (Linux / macOS)

```bash
chmod +x setup_cron.sh && ./setup_cron.sh
```

### Install as a Windows Task Scheduler task

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\setup_windows.ps1
```

### Launch the local web dashboard

```bash
python main.py --dashboard
# Open http://127.0.0.1:8765/
```

---

## Project Structure

```
george/
├── main.py                  # Orchestrator / CLI entry point
├── config.py                # Centralised config from .env
├── logger.py                # Logging setup
├── requirements.txt
├── .env.example             # Template — copy to .env
├── .env                     # Your credentials (never commit this)
│
├── scrapers/
│   ├── canvas.py            # Canvas REST API scraper
│   └── blackboard.py        # Playwright-based Blackboard scraper
│
├── integrations/
│   ├── google_calendar.py   # Google Calendar read/write
│   ├── gmail.py             # Gmail message search
│   └── telegram_bot.py      # Telegram delivery
│
├── agent/
│   ├── prioritizer.py       # Data normalisation + urgency scoring
│   └── briefing.py          # Claude briefing generator
│
├── dashboard/
│   └── server.py            # Local web dashboard (http://127.0.0.1:8765)
│
├── briefings/               # Saved markdown briefings (auto-created)
├── logs/                    # Log files (auto-created)
│
├── setup_cron.sh            # Linux/macOS cron installer
└── setup_windows.ps1        # Windows Task Scheduler installer
```

---

## Adding a New Data Source

1. Create `scrapers/my_source.py` with a class that has a `scrape_all() -> dict` method
   returning at least `{"assignments": [...], "announcements": [...], "errors": [...]}`
2. Add the scraper call in `main.py` inside `run_george()`
3. Pass the result to `Prioritizer.build_snapshot()`

The `Prioritizer` picks up any list named `assignments` or `announcements`
across all source dicts automatically.

---

## Troubleshooting

| Problem | Solution |
|---------|---------|
| Canvas returns 401 | Regenerate the API token in Canvas settings |
| Blackboard session expired | Run `python main.py --setup-blackboard` |
| Google OAuth fails | Delete `token.json` and re-run to re-authorise |
| Telegram `Unauthorized` | Check `TELEGRAM_BOT_TOKEN` — regenerate via @BotFather |
| Claude API error | Verify `ANTHROPIC_API_KEY`; check billing at console.anthropic.com |
| Playwright not found | Run `pip install playwright && playwright install chromium` |
| No briefing generated | Check `logs/george_YYYY-MM-DD.log` for detailed errors |

---

## Environment Variables Reference

| Variable | Required | Description |
|----------|----------|-------------|
| `CANVAS_BASE_URL` | Yes | Your Canvas instance URL |
| `CANVAS_API_TOKEN` | Yes | Canvas personal access token |
| `BLACKBOARD_URL` | Yes | Your Blackboard instance URL |
| `BLACKBOARD_USERNAME` | Yes | Blackboard login username |
| `BLACKBOARD_PASSWORD` | Yes | Blackboard login password |
| `BLACKBOARD_COOKIES_FILE` | No | Path for session cookie cache |
| `BLACKBOARD_HEADLESS` | No | `false` = visible browser for setup |
| `GOOGLE_CREDENTIALS_FILE` | Yes* | Path to Google OAuth JSON |
| `GOOGLE_TOKEN_FILE` | No | Cached token path (auto-created) |
| `GOOGLE_CALENDAR_IDS` | No | Comma-separated calendar IDs |
| `GMAIL_SEARCH_QUERY` | No | Gmail filter query |
| `ANTHROPIC_API_KEY` | Yes | Anthropic API key |
| `CLAUDE_MODEL` | No | Claude model ID |
| `TELEGRAM_BOT_TOKEN` | Yes | Telegram bot token |
| `TELEGRAM_CHAT_ID` | Yes | Your Telegram chat ID |
| `LOOKAHEAD_DAYS` | No | Days ahead to look (default: 7) |

\* Required if using Google Calendar / Gmail integrations.
