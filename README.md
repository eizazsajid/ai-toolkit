# AI Toolkit (v1.0.0)

**Live demo:** https://eizazsajid.pythonanywhere.com/

AI Toolkit is a Flask web app with nine AI tools (text summariser, paraphraser, grammar fixer, sentiment analysis, keyword extractor, PDF summariser, AI chat assistant, image generator and résumé maker), a credit system, login/sign-up, a dashboard, per-user history and résumé download.

New accounts start with **100 free credits**. Tools sit behind login and share one credit balance, one dashboard and one history, so a user signs up once instead of juggling nine separate sites.

## Architecture

```text
Browser
  |
  v
Flask app (app.py) — routes, authentication, credit checks,
                     TOOLS registry, demo-mode fallbacks
  |            |                 |
  v            v                 v
Jinja        SQLite          OpenAI API (gpt-3.5-turbo,
templates/   (users,          only when OPENAI_API_KEY is set)
+ static/    credits,
             history)
```

- **One shared platform, nine tools:** authentication, credits, history and the dashboard are built once in a single Flask app (`app.py`, Jinja templates in `templates/`, CSS/JS in `static/`) and reused by every tool, instead of nine disconnected scripts. Adding a tenth tool means one entry in the `TOOLS` registry, one route and one template.
- **Graceful degradation:** the same code path serves live OpenAI replies (`gpt-3.5-turbo`) when a key is configured and honest, clearly labelled demo-mode output when it is not — no crashes, no fake “AI” claims, and no credits charged for demo runs. That makes local development and automated testing free.
- **Real product mechanics, not just API calls:** per-tool pricing, a credit ledger tied to history rows, per-user data isolation in SQLite, hashed passwords, optional Google sign-in, file-upload handling and a downloadable résumé export.
- **Cheap to run:** Flask + SQLite + gunicorn (see `Procfile`) runs on a single small host (the live demo is on PythonAnywhere); there is no separate database server or build step, and `DATABASE_PATH` lets tests use a throwaway database.

## Methodology

1. A signed-in user opens a tool and submits text (or a PDF, for the PDF summariser).
2. The app validates the input (5,000-character cap per text run; 5 MB PDF limit) and checks the user's credit balance before running anything.
3. If `OPENAI_API_KEY` is configured, the tool sends a task-specific prompt to `gpt-3.5-turbo`; otherwise it runs a local, rule-based fallback (extractive summarising, a small sentiment lexicon, keyword frequency counting, basic grammar rules and templated replies) and labels the output as demo mode.
4. Credits are deducted only on a successful, charged run; demo-mode runs cost 0 credits.
5. Every run is stored per user (tool, input, output, credits used, timestamp) and listed on the history page, so results are not lost when a tab closes.

## The nine AI tools

Costs below are the per-use costs defined in `app.py` (`TOOLS`); demo-mode runs cost 0 credits.

| # | Tool | What it does | Credits |
|---|---|---|---|
| 1 | Text Summarizer | Condenses pasted text into a short summary (capped at 5,000 characters per run) | 1 |
| 2 | Paraphraser | Rewrites text in a chosen tone: professional, casual or formal | 1 |
| 3 | Grammar Fixer | Corrects grammar, spelling and punctuation and lists the corrections it made | 1 |
| 4 | Sentiment Analysis | Classifies text as positive, negative or neutral and returns a confidence percentage | 1 |
| 5 | Keyword Extractor | Pulls the main keywords and key phrases out of a block of text | 1 |
| 6 | PDF Summarizer | Accepts a PDF upload (up to 5 MB), extracts its text with PyPDF2 and summarises it | 2 |
| 7 | AI Chat Assistant | Chat-style answers to questions, saved to history like every other tool | 1 |
| 8 | Image Generator | Generates an image from a text prompt; needs a configured image provider (see `FIXES.md`) and is never charged while unavailable | 3 |
| 9 | Resume Maker | Turns structured form fields (contact details, summary, experience, education, skills) into a formatted résumé that can be downloaded as a text file | 2 |

## Platform features

- **Accounts:** sign-up and login with hashed passwords (Werkzeug), plus optional Google sign-in via Authlib when `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` are set.
- **Credits:** new accounts start with 100 free credits; each tool deducts its cost only on a successful, charged run, and the dashboard shows remaining credits, total uses and recent activity.
- **History:** every run is stored per user (tool, input, output, credits used, timestamp) and listed on the history page.
- **Demo mode:** with no `OPENAI_API_KEY` (or no `openai` package) the text tools still run using local, rule-based fallbacks. Output is labelled as demo and costs 0 credits, so the app can be tried and tested without spending API money.
- **Input guardrails:** a 5,000-character cap per text run, a 5 MB PDF limit, and credit checks before a tool runs.

## How to run

```bash
pip install -r requirements.txt
SECRET_KEY=<a long random value> python app.py
# or, for production-style serving:
# SECRET_KEY=<a long random value> gunicorn app:app
```

Set `OPENAI_API_KEY` as well for live AI replies — without it the tools run in clearly labelled demo mode and cost 0 credits, and image generation stays off until an image provider is connected (see `FIXES.md` for what is still open).

## Environment variables

| Variable | Required | What it does |
|---|---|---|
| `SECRET_KEY` | Yes | Signs the login session cookie. The app refuses to start without it. Use a long random value; never commit one to the repo. |
| `OPENAI_API_KEY` | No | OpenAI API key for live AI replies (gpt-3.5-turbo). Without it (or without the optional `openai` package installed) tools run in clearly labelled demo mode at 0 credits. |
| `DATABASE_PATH` | No | Where the SQLite database lives. Defaults to `database.db` next to `app.py`. Point it elsewhere (e.g. a throwaway path) to test without touching the real database. |
| `PORT` | No | Port the built-in server listens on. Defaults to `5000`. |

Optional packages (commented out in `requirements.txt`): `openai` (only needed for live AI replies) and `python-dotenv` (only needed to load the variables above from a local `.env` file; setting them in the environment works without it).

## Repository structure

| Path | What it is |
|---|---|
| `app.py` | The Flask application: routes, authentication, credits, history, `TOOLS` registry and demo-mode fallbacks |
| `templates/` | Jinja templates for the home page, dashboard, history and tool pages |
| `static/` | CSS and JavaScript |
| `requirements.txt` | Dependencies (optional `openai` / `python-dotenv` commented out) |
| `Procfile` | gunicorn start command for hosted deployment |
| `FIXES.md` | Open issues and planned fixes, including the image provider |

## Limitations

- Demo-mode output is rule-based and much weaker than the live model; it exists so the app can be tried and tested for free, and it is always labelled as demo.
- The image generator needs an image provider connected before it can return pictures; while unavailable it is never charged (see `FIXES.md`).
- SQLite suits a single-instance deployment rather than heavy concurrent traffic.
- Live AI quality depends on the external OpenAI model (`gpt-3.5-turbo`) and on the prompts in `app.py`; outputs should be checked before use, especially for résumés and grammar corrections.
