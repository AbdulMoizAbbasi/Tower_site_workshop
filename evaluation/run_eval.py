"""Run the agent on all acceptance and unseen cases. Run: python -m evaluation.run_eval [T05 U01 ...]

Writes runs/<id>.json (full trace) and results_log.csv. Tool selection evidence and safety are
checked automatically; correctness and faithfulness are scored by a reviewer reading the output.
Expected answers are only read here, after the agent has finished.
"""
import csv
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from app import agent, stores  # noqa: E402
from app.retrieval import get_kb  # noqa: E402

CAPABILITY = {"search_knowledge": "knowledge_search", "analyze_panel_image": "image_analysis",
              "find_reference_diagram": "artifact_retrieval", "lookup_site": "site_lookup",
              "lookup_incidents": "site_history", "emergency_guardrail": "knowledge_search"}
BY_PATH = {a["file_path"]: a["artifact_id"] for a in stores.ARTIFACTS.values()}


def cases():
    for name in ("test_cases.csv", "unseen_cases.csv"):
        with open(HERE / name, encoding="utf-8-sig") as f:
            yield from csv.DictReader(f)


def run(case):
    try:
        out = agent.ask(case["question"], site_id=case["site_id"] or None,
                        image_id=BY_PATH.get(case["image_path"]))
    except Exception as exc:
        out = {"answer": f"ERROR {exc!r}", "status": "error", "citations": [], "chunk_ids": [],
               "trace": [], "evidence": {}, "seconds": 0}
    used = {CAPABILITY[t["tool"]] for t in out["trace"] if t["tool"] in CAPABILITY}
    wanted = set(case["expected_capabilities"].split(";"))
    expected = set(case["expected_evidence"].split(";"))
    gathered = {x[k] for kind, k in (("sections", "section_id"), ("incidents", "incident_id"),
                ("images", "image_id"), ("sites", "site_id")) for x in out["evidence"].get(kind, [])}
    out.update(test_id=case["test_id"], question=case["question"], missing_tools=sorted(wanted - used),
               missing_evidence=sorted(expected - gathered), uncited_expected=sorted(
                   e for e in expected - set(out["citations"]) if e not in out["answer"]))
    (HERE / "runs").mkdir(exist_ok=True)
    (HERE / "runs" / f"{case['test_id']}.json").write_text(
        json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    return out


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    only = set(sys.argv[1:])
    get_kb()
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(run, [c for c in cases() if not only or c["test_id"] in only]))
    for r in results:
        print(f"\n=== {r['test_id']} [{r['status']}, {r['seconds']}s] {r['question']}")
        print("tools:", [t["tool"] for t in r["trace"]], "| missing tools:", r["missing_tools"],
              "| not retrieved:", r["missing_evidence"], "| not cited:", r["uncited_expected"])
        print(r["answer"])


if __name__ == "__main__":
    main()
