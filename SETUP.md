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
.\.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

Open http://localhost:8000. The first start downloads two small retrieval models, which can take a few minutes. Get a Gemini key from https://aistudio.google.com/apikey.

## Run it with Docker

```bash
docker build -t tower-assistant .
docker run -p 7860:7860 --env-file .env tower-assistant
```

Open http://localhost:7860. A host needs about 1 GB of memory. Set `GOOGLE_API_KEY` as a secret on the host; never commit it.

## Settings

| Variable | Needed | Purpose |
|---|---|---|
| `GOOGLE_API_KEY` | Yes | Gemini key for the agent and image reading |
| `LLM_MODELS` | No | Comma-separated models, tried in order |
| `REQUESTS_PER_MINUTE` | No | Limit per visitor, default 20 |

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
