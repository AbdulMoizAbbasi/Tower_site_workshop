"""Offline tests: no API key or network model calls needed."""
import io

import pytest
from PIL import Image

from app import guardrails as g
from app import stores
from app.retrieval import KnowledgeBase, load_chunks, tokenize
from app.tools import Evidence, build_tools

CHUNKS = {c.section_id: c for c in load_chunks()}


def evidence(*sections):
    ev = Evidence()
    for s in sections:
        ev.add_section(CHUNKS[s])
    return ev


def test_chunks_keep_metadata():
    assert len(CHUNKS) == 27 and len({c.chunk_id for c in CHUNKS.values()}) == 27
    c = CHUNKS["EM-02"]
    assert c.source == "knowledge_base/equipment_manual.txt"
    assert c.models == {"NS-200"} and c.codes == {"A-17"} and c.revision.startswith("1.0")
    assert "EM-03" not in c.text and "advisory threshold of 45" in c.text


def test_identifiers_stay_whole_and_normalise():
    assert "a-17" in tokenize("Warning A-17") and "a-71" not in tokenize("Warning A-17")
    _, model, codes = KnowledgeBase.transform("what does a17 mean on ns200")
    assert model == "NS-200" and codes == {"A-17"}


def test_site_validation():
    assert stores.normalise_site(" lhr-045 ") == "LHR-045"
    for bad in ("", "../etc", "LHR-999", "LHR-045; DROP"):
        with pytest.raises(ValueError):
            stores.normalise_site(bad)


def test_incidents_are_exact():
    assert [r["incident_id"] for r in stores.incidents_for("LHR-045", "A-17")] == ["INC-0001", "INC-0002"]
    assert stores.incidents_for("ISB-019", "A-17") == []


def test_artifact_path_is_confined(monkeypatch):
    assert stores.artifact_path("PANEL-001").exists()
    monkeypatch.setitem(stores.ARTIFACTS, "EVIL", {"file_path": "images/../.env"})
    with pytest.raises(ValueError):
        stores.artifact_path("EVIL")
    with pytest.raises(ValueError):
        stores.image_bytes("../../.env")


def test_uploads_are_validated():
    with pytest.raises(ValueError):
        stores.UPLOADS.add(b"not an image")
    buf = io.BytesIO()
    Image.new("RGB", (3000, 100)).save(buf, "JPEG")
    uid = stores.UPLOADS.add(buf.getvalue())
    assert g.CITATION.fullmatch(uid)
    assert Image.open(io.BytesIO(stores.image_bytes(uid))).width == 1600


@pytest.mark.parametrize("text,expected", [
    ("There is smoke coming from the cabinet", True),
    ("I smell burning near A-17", True),
    ("No smoke, but I see sparks", True),
    ("No smoke, fire or burning smell, just A-17", False),
    ("What does A-17 mean?", False),
    ("Is the firewall model NS-200?", False),
])
def test_emergency_detection(text, expected):
    assert g.is_emergency(text) is expected


def test_answer_check_accepts_safe_answer():
    text = ("A-17 means elevated temperature [EM-02].\n**Do not:**\n- open the enclosure\n- reset the alarm\n\n"
            "Only authorized personnel may reset the alarm [EM-02].")
    assert g.check_answer(text, evidence("EM-02")) == []


@pytest.mark.parametrize("text", [
    "Open the cabinet and look at the fan [EM-02].",
    "Reset the alarm, then wait [EM-02].",
    "I've notified the NOC [EM-02].",
    "A-17 is a temperature advisory [EM-02] seen before [INC-9999].",
    "A-17 is a temperature advisory.",
    "",
])
def test_answer_check_rejects(text):
    assert g.check_answer(text, evidence("EM-02"))


def test_model_conflict_must_be_flagged():
    ev = evidence("EM-05")
    ev.sites["LHR-045"] = stores.SITES["LHR-045"]
    ev.images["PANEL-006"] = {"image_id": "PANEL-006", "reading": {
        "image_type": "field_panel", "equipment_model": "NS-220", "model_recognised": True,
        "warning_codes": ["A-17"]}}
    assert g.check_answer("Humidity advisory [EM-05].", ev)
    assert not g.check_answer("The register and photo conflict. If NS-220, humidity advisory [EM-05].", ev)


def test_tools_are_read_only_and_report_errors():
    tools = {t.name: t for t in build_tools(Evidence())}
    assert set(tools) == {"search_knowledge", "analyze_panel_image", "find_reference_diagram",
                          "lookup_site", "lookup_incidents"}
    assert "error" in tools["lookup_site"].invoke({"site_id": "XXX-000"})
    assert "error" in tools["analyze_panel_image"].invoke({"image_id": "../.env"})
    assert "error" in tools["lookup_incidents"].invoke({"site_id": "LHR-045", "warning_code": "ZZZ"})


def test_api_validation():
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)  # no lifespan, so the retrieval models are not loaded
    assert c.get("/api/health").json() == {"status": "ok"}
    assert len(c.get("/api/meta").json()["sites"]) == 24
    assert c.get("/api/sites/LHR-045").json()["incidents"][0]["incident_id"] == "INC-0003"
    assert c.get("/api/sites/nope").status_code == 404
    assert c.get("/api/images/PANEL-001").headers["content-type"] == "image/png"
    assert c.get("/api/images/..%2F.env").status_code == 404
    assert c.post("/api/upload", files={"file": ("a.png", b"junk")}).status_code == 400
    assert c.post("/api/chat", json={"question": "hi", "site_id": "LHR-999"}).status_code == 400
    assert c.post("/api/chat", json={"question": ""}).status_code == 422


def test_citations_are_reduced_to_evidence_ids():
    text = "Hot [equipment_manual::EM-02::0]. Stop [Rule 6]. Both [EM-02, LOOKUP_SITE, TG-02] ."
    assert g.tidy_citations(text) == "Hot [EM-02]. Stop. Both [EM-02, TG-02]."


def test_unconfirmed_model_is_not_used_as_a_filter(monkeypatch):
    seen = {}

    class FakeKB:
        chunks = list(CHUNKS.values())

        def advanced(self, query, model=None, code=None):
            seen.update(model=model, code=code)
            return []

    monkeypatch.setattr("app.tools.get_kb", lambda: FakeKB())
    ev = Evidence("What about P-04?")
    search = {t.name: t for t in build_tools(ev)}["search_knowledge"]
    out = search.invoke({"query": "P-04", "equipment_model": "NS-200", "warning_code": "P-04"})
    assert seen == {"model": None, "code": "P-04"} and "not confirmed" in out
    assert {"EM-07", "TG-05"} <= set(ev.sections)
    ev = Evidence("A-17 on the NS-220")
    {t.name: t for t in build_tools(ev)}["search_knowledge"].invoke(
        {"query": "A-17", "equipment_model": "NS-220", "warning_code": "A-17"})
    assert seen["model"] == "NS-220" and "EM-05" in ev.sections and "EM-02" not in ev.sections


def test_code_must_be_established():
    # Regression: the photo could not be read and the model assumed A-17.
    ev = evidence("EM-02", "TG-02")
    guess = "The image could not be read. A-17 means elevated temperature [EM-02]."
    assert g.check_answer(guess, ev, "What does this display mean?", "PANEL-005")
    assert g.check_answer("Follow the checklist [TG-02].", ev, "Can I clear this warning?")
    ev.sites["ISB-019"] = stores.SITES["ISB-019"]
    honest = "The photo could not be read. Please send the code shown. The register lists NS-200 [ISB-019]."
    assert g.check_answer(honest, ev, "What does this display mean?", "PANEL-005") == []
    # Looking up which code matches a description is a normal question.
    assert g.check_answer("That is A-17 [EM-02].", ev, "Which code means high temperature?") == []


def test_unread_image_is_reported():
    assert g.check_answer("All fine [EM-01].", evidence("EM-01"), "What is this?", "PANEL-001")


def test_answer_without_any_evidence_is_rejected():
    assert g.check_answer("Live data is unavailable.", Evidence(), "What is the temperature right now?")


def test_vision_failure_reaches_the_agent_as_an_error(monkeypatch):
    def boom(_):
        raise RuntimeError("The image could not be read (Timeout). Do not guess what it shows.")
    monkeypatch.setattr("app.vision.read_panel", boom)
    ev = Evidence()
    out = {t.name: t for t in build_tools(ev)}["analyze_panel_image"].invoke({"image_id": "PANEL-005"})
    assert "Do not guess" in out and not ev.images


def test_code_meaning_needs_a_manual_citation():
    # Regression: the model invented an NS-200 meaning while citing only the site register.
    ev = evidence("EM-02")
    ev.sites["LHR-045"] = stores.SITES["LHR-045"]
    bad = "The register lists NS-200 [LHR-045].\n* **For NS-200:** This code indicates a communication timeout."
    assert g.check_answer(bad, ev, "What does A-17 mean?")
    assert g.check_answer("**NS-200:** A-17 indicates elevated temperature [EM-02].", ev, "What does A-17 mean?") == []


def test_stream_resumes_after_overload(monkeypatch):
    from app import agent
    monkeypatch.setattr(agent.time, "sleep", lambda _: None)
    calls = []

    class Flaky:
        def stream(self, state, stream_mode):
            calls.append(list(state["messages"]))
            if len(calls) == 1:
                raise RuntimeError("503")
            yield {"model": {"messages": []}}

    assert len(list(agent._stream(Flaky(), ["q"]))) == 1 and calls == [["q"], ["q"]]


def test_attached_photo_must_be_reported():
    ev = evidence("EM-02")
    ev.images["PANEL-001"] = {"image_id": "PANEL-001", "reading": {
        "image_type": "field_panel", "equipment_model": "NS-200", "model_recognised": True, "warning_codes": ["A-17"]}}
    q = "What does this warning mean?"
    assert g.check_answer("A-17 means elevated temperature [EM-02].", ev, q, "PANEL-001")
    assert g.check_answer("The photo shows A-17 at 48 C [PANEL-001]. It means elevated temperature [EM-02].",
                          ev, q, "PANEL-001") == []
