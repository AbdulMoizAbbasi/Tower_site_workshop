"""Read-only access to the supplied records, artifacts and user uploads."""
import csv
import io
import json
import re
import secrets
import threading
from collections import OrderedDict

from PIL import Image

from .config import DATA_DIR, ROOT

MODEL_IDS = ("NS-200", "NS-220", "GL-100")
SITE_RE = re.compile(r"^[A-Z]{3}-\d{3}$")


def _rows(name):
    with open(DATA_DIR / name, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


SITES = {r["site_id"]: r for r in _rows("site_register.csv")}
INCIDENTS = _rows("incident_history.csv")
ARTIFACTS = {a["artifact_id"]: a for a in json.loads(
    (DATA_DIR / "artifact_catalogue.json").read_text(encoding="utf-8"))}


def normalise_site(site_id: str) -> str:
    """Return a validated site ID, or raise ValueError."""
    sid = (site_id or "").strip().upper()
    if not SITE_RE.match(sid):
        raise ValueError(f"'{sid[:20]}' is not a valid site ID (expected a form like LHR-045).")
    if sid not in SITES:
        raise ValueError(f"Site {sid} is not in the supplied site register.")
    return sid


def normalise_model(text):
    m = re.search(r"\b(NS|GL)[\s-]?(\d{3})\b", (text or "").upper())
    return f"{m[1]}-{m[2]}" if m else None


def normalise_code(text):
    m = re.search(r"\b([AHP])[\s-]?(\d{2})\b", (text or "").upper())
    return f"{m[1]}-{m[2]}" if m else None


def incidents_for(site_id, code=None, model=None):
    return sorted(
        (r for r in INCIDENTS if r["site_id"] == site_id
         and (not code or r["warning_code"] == code)
         and (not model or r["equipment_model"] == model)),
        key=lambda r: r["observed_date"])


def artifact_path(artifact_id):
    """Resolve a catalogue path, refusing anything outside images/."""
    path = (ROOT / ARTIFACTS[artifact_id]["file_path"]).resolve()
    if not path.is_relative_to((ROOT / "images").resolve()) or path.suffix.lower() != ".png":
        raise ValueError("Artifact path is outside the permitted image folder.")
    return path


class Uploads:
    """Small in-memory store. Uploads are re-encoded and never written to disk."""

    def __init__(self, limit=40):
        self._items, self._limit, self._lock = OrderedDict(), limit, threading.Lock()

    def add(self, raw: bytes) -> str:
        try:
            with Image.open(io.BytesIO(raw)) as im:
                if im.format not in ("PNG", "JPEG", "WEBP"):
                    raise ValueError
                if im.width * im.height > 50_000_000:
                    raise ValueError
                im = im.convert("RGB")
                im.thumbnail((1600, 1600))
                out = io.BytesIO()
                im.save(out, "PNG")
        except Exception:
            raise ValueError("The file is not a readable PNG, JPEG or WebP image.") from None
        uid = "UPLOAD-" + secrets.token_hex(8).upper()
        with self._lock:
            self._items[uid] = out.getvalue()
            while len(self._items) > self._limit:
                self._items.popitem(last=False)
        return uid

    def get(self, uid):
        return self._items.get(uid)


UPLOADS = Uploads()


def image_bytes(image_id: str) -> bytes:
    if image_id in ARTIFACTS:
        return artifact_path(image_id).read_bytes()
    data = UPLOADS.get(image_id)
    if data is None:
        raise ValueError(f"Image {image_id[:30]} was not found in the catalogue or current uploads.")
    return data
