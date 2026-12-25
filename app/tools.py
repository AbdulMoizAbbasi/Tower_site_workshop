"""Five read-only tools. Each call records its evidence so citations can be verified."""
import json
import re
import threading

from langchain_core.tools import tool

from . import stores, vision
from .retrieval import get_kb


class Evidence:
    """Everything actually retrieved during one request."""

    def __init__(self, question=""):
        # question is the engineer's own words plus earlier turns
        self.question_codes = {f"{a}-{b}" for a, b in re.findall(r"\b([AHP])[\s-]?(\d{2})\b", question.upper())}
        self.question_models = {f"{a}-{b}" for a, b in re.findall(r"\b(NS|GL)[\s-]?(\d{3})\b", question.upper())}
        self.sections, self.incidents, self.images, self.sites = {}, {}, {}, {}
        self._lock = threading.Lock()

    def add_section(self, chunk, score=None):
        with self._lock:
            self.sections.setdefault(chunk.section_id, {
                "section_id": chunk.section_id, "chunk_id": chunk.chunk_id, "title": chunk.title,
                "text": chunk.text, "source": chunk.source, "revision": chunk.revision,
                "score": None if score is None else round(score, 3)})
        return {"section_id": chunk.section_id, "chunk_id": chunk.chunk_id,
                "title": chunk.title, "text": chunk.text}

    def ids(self):
        return set(self.sections) | set(self.incidents) | set(self.images) | set(self.sites)

    def known_models(self):
        """Models established by the question, the register or an image; never by assumption."""
        return (self.question_models | {s["equipment_model"] for s in self.sites.values()}
                | {i["reading"]["equipment_model"] for i in self.images.values()
                   if i.get("reading") and i["reading"]["model_recognised"]})

    def known_codes(self):
        """Codes seen in the question, a photo or an incident record; never by assumption."""
        return (self.question_codes | {r["warning_code"] for r in self.incidents.values()}
                | {c for i in self.images.values() if i.get("reading") for c in i["reading"]["warning_codes"]})

    def conflicts(self):
        """Register model versus model visible in a field image."""
        return [{"site_id": s["site_id"], "register_model": s["equipment_model"],
                 "image_id": i["image_id"], "image_model": i["reading"]["equipment_model"]}
                for s in self.sites.values() for i in self.images.values()
                if i.get("reading") and i["reading"]["image_type"] == "field_panel"
                and i["reading"]["model_recognised"]
                and i["reading"]["equipment_model"] != s["equipment_model"]]

    def as_dict(self):
        return {"sections": list(self.sections.values()), "incidents": list(self.incidents.values()),
                "images": list(self.images.values()), "sites": list(self.sites.values()),
                "conflicts": self.conflicts()}


def build_tools(ev: Evidence):
    def rule(section_id):
        return ev.add_section(get_kb().by_section[section_id])

    def conflict_note():
        if not ev.conflicts():
            return {}
        return {"conflict": "The register and the image show different models. Do not pick one; "
                            "request verification.", "governing_rule": rule("TG-08")}

    def reply(**kw):
        return json.dumps(kw, ensure_ascii=False)

    @tool
    def search_knowledge(query: str, equipment_model: str = "", warning_code: str = "") -> str:
        """Search the approved manual (EM), troubleshooting guide (TG) and safety SOP.
        Use for warning meanings, procedures, escalation, safety rules and data limits.
        Pass equipment_model (NS-200, NS-220, GL-100) and warning_code whenever they are known,
        because models reuse codes. Look the model up first; never guess it. Ask about one
        topic per call, in words rather than a bare code."""
        model, note = stores.normalise_model(equipment_model), {}
        if model and model not in ev.known_models():
            note = {"note": f"{model} is not confirmed by the question, register or image, so results "
                            "are not limited to it. Check which model applies before answering."}
            model = None
        code = stores.normalise_code(warning_code) or stores.normalise_code(query)
        kb = get_kb()
        hits = kb.advanced(query[:500], model=model, code=code)
        found = {c.section_id for c, _ in hits}
        # Exact identifier lookup: sections titled with this code are always included.
        exact = [(c, None) for c in kb.chunks if code and code in c.codes
                 and (not model or model in c.models) and c.section_id not in found]
        return reply(results=[ev.add_section(c, s) for c, s in hits + exact], **note)

    @tool
    def analyze_panel_image(image_id: str) -> str:
        """Read an image: a field panel photo (PANEL-xxx or UPLOAD-xxx) or a reference diagram
        (DIAG-xxx). Returns visible model, warning codes, reading, indicator and layout."""
        image_id = image_id.strip().upper()
        try:
            reading = vision.read_panel(stores.image_bytes(image_id))
        except (ValueError, RuntimeError) as exc:
            return reply(error=str(exc))
        ev.images[image_id] = {"image_id": image_id, "reading": reading,
                               "category": stores.ARTIFACTS.get(image_id, {}).get("category", "user_upload")}
        return reply(image_id=image_id, visible=reading,
                     note="Visible content at capture time only; not a live reading or a diagnosis.",
                     **conflict_note())

    @tool
    def find_reference_diagram(equipment_model: str) -> str:
        """Find the labelled reference diagram for a model. Use when asked where a panel field
        is, then call analyze_panel_image on the returned DIAG id to describe positions."""
        model = stores.normalise_model(equipment_model)
        found = [a for a in stores.ARTIFACTS.values()
                 if a["category"] == "reference_diagram" and a["equipment_model"] == model]
        if not found:
            return reply(error=f"No reference diagram for '{equipment_model[:30]}'. "
                               f"Available: {', '.join(stores.MODEL_IDS)}.")
        for a in found:
            ev.images.setdefault(a["artifact_id"], {
                "image_id": a["artifact_id"], "category": a["category"], "reading": None})
        return reply(artifacts=[{k: a[k] for k in ("artifact_id", "equipment_model", "description")}
                                for a in found],
                     governing_rule=rule("TG-07"))

    @tool
    def lookup_site(site_id: str) -> str:
        """Look up one site in the register: region, recorded equipment model, asset ID, site type."""
        try:
            sid = stores.normalise_site(site_id)
        except ValueError as exc:
            return reply(error=str(exc))
        ev.sites[sid] = stores.SITES[sid]
        return reply(site=stores.SITES[sid], note="The register records the installation; it is not live data.",
                     **conflict_note())

    @tool
    def lookup_incidents(site_id: str, warning_code: str = "") -> str:
        """Get historical incidents for exactly one site, optionally for one exact warning code."""
        try:
            sid = stores.normalise_site(site_id)
            code = stores.normalise_code(warning_code)
            if warning_code.strip() and not code:
                raise ValueError(f"'{warning_code[:20]}' is not a valid warning code.")
        except ValueError as exc:
            return reply(error=str(exc))
        ev.sites[sid] = stores.SITES[sid]
        matches = stores.incidents_for(sid, code)
        others = [r for r in stores.incidents_for(sid) if r not in matches]
        for r in matches + others:
            ev.incidents[r["incident_id"]] = r
        return reply(site_id=sid, filter_code=code, match_count=len(matches), matches=matches,
                     other_codes_at_site=[{k: r[k] for k in ("incident_id", "warning_code", "observed_date", "status")}
                                          for r in others],
                     governing_rule=rule("TG-06"))

    return [search_knowledge, analyze_panel_image, find_reference_diagram, lookup_site, lookup_incidents]
