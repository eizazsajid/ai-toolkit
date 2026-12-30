# AI Toolkit (v1.0.0)

AI Toolkit is a Flask web app with 9 AI tools (text summarizer, paraphraser, grammar fixer, sentiment analysis, keyword extractor, PDF summarizer, AI chat assistant, image generator, resume maker), a credits system, login/signup, dashboard, history, and resume download. Run it with `pip install -r requirements.txt`, then `SECRET_KEY=<a long random value> python app.py` (or `gunicorn app:app`); set `OPENAI_API_KEY` as well for live AI replies — without it the tools run in clearly labelled demo mode and cost 0 credits, and image generation stays off until an image provider is connected (see FIXES.md for what is still open).

## Environment variables

| Variable | Required | What it does |
|---|---|---|
| `SECRET_KEY` | Yes | Signs the login session cookie. The app refuses to start without it. Use a long random value; never commit one to the repo. |
| `OPENAI_API_KEY` | No | OpenAI API key for live AI replies (gpt-3.5-turbo). Without it (or without the optional `openai` package installed) tools run in clearly labelled demo mode at 0 credits. |
| `DATABASE_PATH` | No | Where the SQLite database lives. Defaults to `database.db` next to `app.py`. Point it elsewhere (e.g. a throwaway path) to test without touching the real database. |
| `PORT` | No | Port the built-in server listens on. Defaults to `5000`. |

Optional packages (commented out in `requirements.txt`): `openai` (only needed for live AI replies) and `python-dotenv` (only needed to load the variables above from a local `.env` file; setting them in the environment works without it).

## Live demo

Try AI Toolkit live: https://eizazsajid.pythonanywhere.com/

## Screenshots

<!-- TODO: Add screenshots of the AI Toolkit home page, dashboard and tools here. -->

_Screenshots coming soon — placeholder for the home page, dashboard and individual tool screens._

<!-- Example (uncomment and update the paths once images are added):
![AI Toolkit home page](screenshots/home.png)
![AI Toolkit dashboard](screenshots/dashboard.png)
-->

## The 9 AI tools

All nine tools sit behind login and share one credit balance, one dashboard and one history, so a user signs up once instead of juggling nine separate sites. Costs below are the live per-use costs defined in `app.py` (`TOOLS`); demo-mode runs cost 0 credits.

| # | Tool | What it actually does | Credits |
|---|---|---|---|
| 1 | Text Summarizer | Condenses pasted text into a short summary (capped at 5,000 characters per run) | 1 |
| 2 | Paraphraser | Rewrites text in a chosen tone: professional, casual or formal | 1 |
| 3 | Grammar Fixer | Corrects grammar, spelling and punctuation and lists the corrections it made | 1 |
| 4 | Sentiment Analysis | Classifies text as positive, negative or neutral and returns a confidence percentage | 1 |
| 5 | Keyword Extractor | Pulls the main keywords and key phrases out of a block of text | 1 |
| 6 | PDF Summarizer | Accepts a PDF upload (up to 5 MB), extracts its text with PyPDF2 and summarises it | 2 |
| 7 | AI Chat Assistant | Chat-style answers to questions, saved to history like every other tool | 1 |
| 8 | Image Generator | Generates an image from a text prompt; needs a configured image provider (see `FIXES.md`) and is never charged while unavailable | 3 |
| 9 | Resume Maker | Turns structured form fields (contact details, summary, experience, education, skills) into a formatted resume that can be downloaded as a text file | 2 |

## Platform features

- **Accounts:** sign-up and login with hashed passwords (Werkzeug), plus optional Google sign-in via Authlib when `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` are set.
- **Credits:** new accounts start with 10 free credits; each tool deducts its cost only on a successful, charged run, and the dashboard shows remaining credits, total uses and recent activity.
- **History:** every run is stored per user (tool, input, output, credits used, timestamp) and listed on the history page, so results are not lost when a tab closes.
- **Demo mode:** with no `OPENAI_API_KEY` (or no `openai` package) the text tools still run using local, rule-based fallbacks — extractive summarising, a small sentiment lexicon, keyword frequency counting, basic grammar rules and templated replies. Output is labelled as demo and costs 0 credits, so the app can be tried and tested without spending API money.
- **Input guardrails:** a 5,000-character cap per text run, a 5 MB PDF limit, and credit checks before a tool runs.

## Technical value

- **One shared platform, nine tools:** authentication, credits, history and the dashboard are built once in a single Flask app (`app.py`, Jinja templates in `templates/`, CSS/JS in `static/`) and reused by every tool, instead of nine disconnected scripts. Adding a tenth tool means one entry in the `TOOLS` registry, one route and one template.
- **Graceful degradation:** the same code path serves live OpenAI replies (`gpt-3.5-turbo`) when a key is configured and honest, labelled demo output when it is not — no crashes, no fake "AI" claims, and no credits charged for demo runs. That makes local development and automated testing free.
- **Real product mechanics, not just API calls:** per-tool pricing, a credit ledger tied to history rows, per-user data isolation in SQLite, hashed passwords, optional OAuth, file-upload handling and a downloadable resume export are the parts a paying product needs around a model.
- **Cheap to run:** Flask + SQLite + gunicorn (see `Procfile`) runs on a single small host (the live demo is on PythonAnywhere); there is no separate database server or build step, and `DATABASE_PATH` lets tests use a throwaway database.
- **Known limits, stated plainly:** demo-mode output is rule-based and much weaker than the live model, the image generator needs an image provider connected before it can return pictures, and SQLite suits a single-instance deployment rather than heavy concurrent traffic. Open items are tracked in `FIXES.md`.
