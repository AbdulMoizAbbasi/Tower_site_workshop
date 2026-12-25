"""Interface tests with a fake agent: no key or model calls."""
import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

from app import agent, retrieval  # noqa: E402
from app.tools import Evidence  # noqa: E402


@pytest.fixture
def at(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "test")
    monkeypatch.setattr(retrieval, "get_kb", lambda: None)
    return AppTest.from_file("../streamlit_app.py", default_timeout=60)


def fake_run(question, site_id=None, image_id=None, history=None):
    ev = Evidence()
    ev.add_section({c.section_id: c for c in retrieval.load_chunks()}["EM-02"])
    yield {"type": "tool_end", "tool": "search_knowledge", "args": {"query": "x"}, "ok": True}
    yield {"type": "answer", "answer": f"{site_id} {image_id} [EM-02]", "status": "ok", "citations": ["EM-02"],
           "evidence": ev.as_dict(), "trace": [], "seconds": 1.0}


def test_demo_runs_and_shows_sources(at, monkeypatch):
    monkeypatch.setattr(agent, "run", fake_run)
    at.run()
    assert not at.exception and "panel showing" in at.header[0].value
    at.button(key="Full investigation").click().run()
    assert not at.exception
    text = " ".join(m.value for m in at.markdown)
    assert "LHR-045 PANEL-001 :green-badge[EM-02]" in text
    assert at.selectbox(key="site").value == "LHR-045"
    assert any("EM-02" in e.label for e in at.expander)


def test_overload_shows_a_clear_message(at, monkeypatch):
    def busy(*_a, **_k):
        raise RuntimeError("503 UNAVAILABLE")
        yield
    monkeypatch.setattr(agent, "run", busy)
    at.run()
    at.button(key="Unsafe request").click().run()
    assert not at.exception and "busy" in at.error[0].value
