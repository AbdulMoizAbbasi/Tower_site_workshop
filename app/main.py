"""FastAPI service: static frontend, read-only data endpoints and a streaming chat endpoint."""
import json
import logging
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import List, Literal, Optional

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import agent, stores
from .config import MAX_UPLOAD_BYTES, MODELS, REQUESTS_PER_MINUTE, STATIC_DIR
from .retrieval import get_kb

log = logging.getLogger("tower")


@asynccontextmanager
async def lifespan(_app):
    threading.Thread(target=get_kb, daemon=True).start()  # warm up without delaying startup
    yield


app = FastAPI(title="Tower Site Assistant", lifespan=lifespan)
_hits, _hits_lock = defaultdict(deque), threading.Lock()


def rate_limit(request: Request):
    # Behind the hosting proxy the last forwarded address is the one the proxy itself saw.
    fwd = request.headers.get("x-forwarded-for", "")
    ip = fwd.split(",")[-1].strip() or (request.client.host if request.client else "?")
    now = time.time()
    with _hits_lock:
        if len(_hits) > 5000:
            _hits.clear()
        q = _hits[ip]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= REQUESTS_PER_MINUTE:
            raise HTTPException(429, "Too many requests. Please wait a minute and try again.")
        q.append(now)


class Turn(BaseModel):
    role: Literal["engineer", "assistant"]
    text: str = Field(max_length=4000)


class ChatIn(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    site_id: Optional[str] = None
    image_id: Optional[str] = None
    history: List[Turn] = Field(default_factory=list, max_length=6)


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/meta")
def meta():
    return {"sites": list(stores.SITES.values()), "artifacts": list(stores.ARTIFACTS.values()),
            "incident_count": len(stores.INCIDENTS), "model": MODELS[0]}


@app.get("/api/sites/{site_id}")
def site(site_id: str):
    try:
        sid = stores.normalise_site(site_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    return {"site": stores.SITES[sid], "incidents": stores.incidents_for(sid)[::-1]}


@app.get("/api/images/{image_id}")
def image(image_id: str):
    if image_id in stores.ARTIFACTS:
        return FileResponse(stores.artifact_path(image_id), media_type="image/png")
    data = stores.UPLOADS.get(image_id)
    if data is None:
        raise HTTPException(404, "Image not found.")
    return Response(data, media_type="image/png")


@app.post("/api/upload")
def upload(request: Request, file: UploadFile = File(...)):
    rate_limit(request)
    raw = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "The image is larger than 8 MB.")
    try:
        return {"image_id": stores.UPLOADS.add(raw)}
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/chat")
def chat(body: ChatIn, request: Request):
    rate_limit(request)
    try:
        site_id = stores.normalise_site(body.site_id) if body.site_id else None
        if body.image_id:
            stores.image_bytes(body.image_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc))

    def events():
        try:
            for event in agent.run(body.question.strip(), site_id, body.image_id,
                                   [t.model_dump() for t in body.history]):
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        except Exception as exc:
            log.exception("chat failed")
            busy = "429" in str(exc) or "503" in str(exc)
            err = {"type": "error", "message": "The AI service is busy. Wait a minute, then ask again." if busy
                   else "The AI service didn't respond. Please try again in a moment."}
            yield f"data: {json.dumps(err)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
