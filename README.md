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
