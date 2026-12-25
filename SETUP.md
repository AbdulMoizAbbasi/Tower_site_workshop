# Setup and links

| | |
|---|---|
| **GitHub repository** | https://github.com/AbdulMoizAbbasi/Tower_site_workshop |
| **Public app** | Not deployed yet. The link goes here once hosting is live. |

## Run it locally (Windows, Python 3.10 or newer)

```powershell
git clone https://github.com/AbdulMoizAbbasi/Tower_site_workshop.git
cd Tower_site_workshop
py -3.10 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .env.example .env      # then put your Gemini key in .env
.\.venv\Scripts\python -m streamlit run streamlit_app.py
```

Open http://localhost:8501. The first start downloads two small retrieval models, which can take a few minutes. Get a Gemini key from https://aistudio.google.com/apikey.

There is also a custom HTML interface over the same agent: `.\.venv\Scripts\python -m uvicorn app.main:app --port 8000`, then open http://localhost:8000.

## Deploy on Streamlit Community Cloud

1. Sign in at https://share.streamlit.io with the GitHub account that owns the repository.
2. Click **Create app**, then choose to deploy from an existing repository.
3. Repository `AbdulMoizAbbasi/Tower_site_workshop`, branch `main`, file `streamlit_app.py`. Pick an app URL.
4. Open **Advanced settings**, choose Python 3.12, and paste this under **Secrets** with your real key:

   ```toml
   GOOGLE_API_KEY = "your_key"
   LLM_MODELS = "gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-3.5-flash"
   ```
5. Save and deploy. The app sleeps after 12 hours without visitors; opening the link wakes it.

## Settings

| Variable | Needed | Purpose |
|---|---|---|
| `GOOGLE_API_KEY` | Yes | Gemini key for the agent and image reading |
| `LLM_MODELS` | No | Comma-separated models, tried in order |
| `REQUESTS_PER_MINUTE` | No | Limit per visitor in the HTML interface, default 20 |

## Tests and evaluation

```powershell
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python -m pytest -q tests             # offline, no key needed
.\.venv\Scripts\python evaluation\retrieval_eval.py   # basic vs advanced retrieval, no key needed
.\.venv\Scripts\python evaluation\run_eval.py         # all 16 agent cases, uses Gemini
```

## If something goes wrong

- **"The AI service is busy"**: the Gemini free tier allowed 15 requests a minute per lite model when we tested, and one question uses about 3 to 5. Wait a minute.
- **"GOOGLE_API_KEY is not set"** in the server log: check that `.env` is in the project folder.
