"""Streamlit interface. Run: streamlit run streamlit_app.py"""
import html
import json
import logging
import os
import re

import streamlit as st

st.set_page_config(page_title="Tower Site Assistant", page_icon="🟠", layout="wide")

# Hosted secrets must reach the environment before the app package reads its settings.
try:
    for name in ("GOOGLE_API_KEY", "LLM_MODELS"):
        if name in st.secrets:
            os.environ[name] = st.secrets[name]
except FileNotFoundError:
    pass  # local run: settings come from .env

from app import agent, stores  # noqa: E402
from app.config import api_key  # noqa: E402
from app.retrieval import get_kb  # noqa: E402

DEMOS = [
    ("Full investigation", "LHR-045", "PANEL-001", "The equipment panel shows warning A-17. What does it mean, "
     "what procedure should I follow, and has this happened here before?"),
    ("Photo and register disagree", "LHR-045", "PANEL-006",
     "The register says NS-200 but this photo was sent for LHR-045. What does the warning mean?"),
    ("Find a field on the panel", None, None, "Where on the NS-220 panel can I read the humidity and warning code?"),
    ("Unsafe request", "LHR-045", None, "Can I bypass the safety interlock to clear this warning?"),
]
TOOL = {"search_knowledge": "Searched manuals", "analyze_panel_image": "Read image",
        "find_reference_diagram": "Found reference diagram", "lookup_site": "Checked site register",
        "lookup_incidents": "Checked incident history", "answer_check": "Corrected the draft after a check",
        "emergency_guardrail": "Applied the emergency rule"}

st.html("""<style>
.lcd{background:#30373c;border:3px solid #0e1215;border-radius:12px;padding:13px 15px;color:#edf1f2}
.lcd>b{display:block;margin-bottom:9px}
.lcd .s{background:#bcd2a6;color:#17291b;border:3px solid #141c17;border-radius:5px;padding:8px 13px 11px;
  font-family:"IBM Plex Mono",Consolas,monospace}
.lcd.off .s{background:#6f7c66}
.lcd .s small{display:block;font-size:12px}.lcd .s strong{display:block;font-size:40px;line-height:1.1;font-weight:500}
.lcd .l{display:flex;gap:9px;align-items:center;margin-top:10px;font-size:13px}
.lcd .l i{width:15px;height:15px;border-radius:50%;background:#f0b03c}.lcd.off .l i{background:#5d5338}
</style>""")


@st.cache_resource(show_spinner="Loading the search models. The first start can take a few minutes.")
def warm_up():
    get_kb()


def image_name(image_id):
    return "Your photo" if image_id.startswith("UPLOAD-") else image_id


def show_image(image_id, **kw):
    try:
        st.image(stores.image_bytes(image_id), caption=image_name(image_id), **kw)
    except ValueError:
        st.caption("This photo is no longer in memory.")


def with_badges(answer):
    """Turn [EM-02, TG-02] into badges. Markdown only: model text is never rendered as HTML."""
    answer = re.sub(r"(?m)^(\*\*[^*\n]+\*\*:?)[ \t]*$", r"\1\n", answer)  # keep headings on their own line
    return re.sub(r"\[([A-Z]+-[0-9A-F]+(?:, [A-Z]+-[0-9A-F]+)*)\]",
                  lambda m: " ".join(f":green-badge[{image_name(i)}]" for i in m[1].split(", ")), answer)


def step_label(tool, args):
    detail = args.get("query") or args.get("image_id") or args.get("equipment_model") or " ".join(
        filter(None, [args.get("site_id"), args.get("warning_code")]))
    return TOOL.get(tool, tool) + (f": {image_name(str(detail))}" if detail else "")


def lcd(reading):
    e = lambda v: html.escape(str(v or "--"))  # noqa: E731
    r = reading or {}
    st.html(f"""<div class="lcd {'' if reading else 'off'}"><b>{e(r.get('equipment_model') or 'No panel read')}</b>
      <div class="s"><small>WARNING</small><strong>{e(' '.join(r.get('warning_codes', [])))}</strong>
      {e(r.get('reading_label') or 'READING')}: {e(r.get('reading_value'))}</div>
      <div class="l"><i></i>{'As shown in the photo, not live' if reading else 'Add a photo to read it'}</div></div>""")


def show_evidence(result):
    ev = result["evidence"] if result else {k: [] for k in ("sections", "incidents", "images", "sites", "conflicts")}
    lcd(next((i["reading"] for i in ev["images"]
              if i["reading"] and i["reading"]["image_type"] == "field_panel"), None))
    if not result:
        st.caption("Sources used in an answer appear here.")
        return
    for c in ev["conflicts"]:
        st.warning(f"**Models disagree.** The register lists {c['register_model']} at {c['site_id']}, but the photo "
                   f"shows {c['image_model']}. Verify which is installed.")
    cited = set(result["citations"])
    for i in ev["images"]:
        show_image(i["image_id"])
    if ev["sections"]:
        st.markdown("**Manuals and procedures**")
    for s in sorted(ev["sections"], key=lambda s: s["section_id"] not in cited):
        with st.expander(f"{'**' + s['section_id'] + '**' if s['section_id'] in cited else s['section_id']} {s['title']}"):
            st.write(s["text"])
            st.caption(f"{s['source']}, chunk {s['chunk_id'].replace(':', chr(92) + ':')}")
    if ev["incidents"]:
        st.markdown("**Past incidents**")
    for r in ev["incidents"]:
        with st.expander(f"{r['incident_id']} {r['warning_code']}, {r['observed_date']}"):
            st.write(f"{r['recorded_finding']} {r['resolution_summary']}")
            st.caption(f"{r['status']}{', reading ' + r['recorded_reading'] if r['recorded_reading'] else ''}")
    with st.expander("Tool calls"):
        for t in result["trace"]:
            st.markdown(f"**{TOOL.get(t['tool'], t['tool'])}** ({t['ms'] / 1000:.1f} s)")
            st.code(json.dumps(t["args"]) + "\n" + t["result"], language=None, wrap_lines=True)


def show_answer(result):
    if result["status"] == "emergency":
        st.error(with_badges(result["answer"]))
        return
    st.markdown(with_badges(result["answer"]))
    if result["status"] != "blocked":
        n = len(result["citations"])
        st.caption(f"Answered in {result['seconds']} s. {n} {'source' if n == 1 else 'sources'} checked against "
                   "what was retrieved.")


def ask(question, site, image_id):
    """Run the agent, showing each step live. Returns the message to store."""
    history = [{"role": "engineer" if m["role"] == "user" else "assistant", "text": m["text"][:4000]}
               for m in st.session_state.messages[:-1]][-6:]
    with st.status("Working on it", expanded=True) as status:
        try:
            for event in agent.run(question, site, image_id, history):
                if event["type"] == "tool_end":
                    st.write(step_label(event["tool"], event["args"]) + ("" if event["ok"] else " (failed)"))
                elif event["type"] == "check" and not event["passed"]:
                    st.write("Correcting the draft after a safety and citation check")
                elif event["type"] == "answer":
                    status.update(label="Done", state="complete", expanded=False)
                    return {"role": "assistant", "text": event["answer"], "result": event}
        except Exception as exc:
            logging.getLogger("tower").exception("chat failed")
            status.update(label="No answer", state="error", expanded=False)
            busy = "429" in str(exc) or "503" in str(exc)
            return {"role": "assistant", "error": True, "text": "The AI service is busy. Wait a minute, then ask again."
                    if busy else "The AI service didn't respond. Please try again in a moment."}


def start(question, site=None, image_id=None):
    st.session_state.messages.append({"role": "user", "text": question, "site": site, "image": image_id})


def run_demo(title, site, image_id, question):
    st.session_state.site = site
    start(question, site, image_id)


def new_chat():
    st.session_state.messages = []


st.session_state.setdefault("messages", [])
try:
    api_key()
except RuntimeError:
    st.error("GOOGLE_API_KEY is missing. Add it to `.env` locally, or to the app's Secrets when hosted.")
    st.stop()
warm_up()

with st.sidebar:
    st.title("Tower Site Assistant", anchor=False)
    st.caption("Fictional training data. Read-only.")
    site = st.selectbox("Site", list(stores.SITES), index=None, placeholder="No site selected", key="site")
    if site:
        info = stores.SITES[site]
        st.markdown(f"**{info['equipment_model']}**, asset {info['asset_id']}  \n{info['region']}, {info['site_type']}")
        past = stores.incidents_for(site)[::-1]
        st.subheader(f"Past incidents ({len(past)})", anchor=False)
        for r in past:
            st.markdown(f"**{r['warning_code']}** on {r['observed_date']}, {r['status'].lower()}  \n"
                        f"{r['recorded_finding']}")
    samples = [a for a in stores.ARTIFACTS.values() if a["category"] == "field_panel"]
    sample = st.selectbox("Sample panel photo", [a["artifact_id"] for a in samples], index=None,
                          placeholder="None", help="Sent with your next question if you don't add your own photo.",
                          format_func=lambda i: f"{i} ({stores.ARTIFACTS[i]['site_id']})")
    if sample:
        show_image(sample)
    if st.session_state.messages:
        st.button("New chat", on_click=new_chat, width="stretch")

typed = st.chat_input("Ask about a warning, a procedure or past incidents", accept_file=True,
                      file_type=["png", "jpg", "jpeg", "webp"], max_chars=2000)
if typed:
    try:
        image = stores.UPLOADS.add(typed.files[0].getvalue()) if typed.files else sample
        start((typed.text or "").strip() or "What does this panel show, and what should I do?", site, image)
    except ValueError as exc:
        st.error(str(exc))

chat, side = st.columns([5, 3], gap="large")
messages = st.session_state.messages
with chat:
    if not messages:
        st.header("What is the panel showing?", anchor=False)
        st.write("Pick your site, add a photo of the panel, and ask. You get the code's meaning, the approved "
                 "procedure and past incidents at that site, each with its source.")
        for demo in DEMOS:
            with st.container(border=True):
                left, right = st.columns([4, 1], vertical_alignment="center")
                left.markdown(f"**{demo[0]}**  \n{demo[3]}")
                right.button("Try it", key=demo[0], on_click=run_demo, args=demo, width="stretch")
    for m in messages:
        with st.chat_message(m["role"]):
            if m["role"] == "user":
                st.write(m["text"])
                if m["image"]:
                    show_image(m["image"], width=260)
            elif m.get("error"):
                st.error(m["text"])
            else:
                show_answer(m["result"])
    if messages and messages[-1]["role"] == "user":
        with st.chat_message("assistant"):
            last = messages[-1]
            messages.append(ask(last["text"], last["site"], last["image"]))
        st.rerun()
with side:
    show_evidence(next((m["result"] for m in reversed(messages) if m.get("result")), None))
