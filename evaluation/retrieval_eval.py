"""Compare basic and advanced retrieval at a fixed k. Run: python -m evaluation.retrieval_eval"""
import csv
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.retrieval import get_kb  # noqa: E402
from app.stores import SITES  # noqa: E402

HERE = Path(__file__).parent
ACCEPTANCE = ["T01", "T02", "T05", "T07", "T08", "T09", "T10"]


def load(name):
    with open(HERE / name, encoding="utf-8-sig") as f:
        return {r["test_id"]: r for r in csv.DictReader(f)}


def score(found, expected):
    ranks = [i for i, s in enumerate(found, 1) if s in expected]
    return len(ranks) / len(found), len(ranks) / len(expected), (1 / ranks[0] if ranks else 0)


def main():
    kb, valid = get_kb(), {s["section_id"] for s in json.loads((HERE / "section_index.json").read_text("utf-8"))}
    groups = {"acceptance": {k: v for k, v in load("test_cases.csv").items() if k in ACCEPTANCE},
              "unseen": load("unseen_cases.csv")}
    report = {}
    cache = {}  # retrieve once at k=5; k=3 is the same ranking cut shorter
    for group, cases in groups.items():
        for k in (3, 5):
            per_case, totals = [], {"basic": [], "advanced": []}
            for tid, c in cases.items():
                expected = {e for e in c["expected_evidence"].split(";") if re.match(r"(EM|TG|SOP)-", e)} & valid
                # The register model is what lookup_site gives the agent at runtime.
                model = SITES[c["site_id"]]["equipment_model"] if c["site_id"] else None
                if tid not in cache:
                    cache[tid] = {"basic": kb.basic(c["question"], 5),
                                  "advanced": kb.advanced(c["question"], 5, model=model)}
                runs = {name: hits[:k] for name, hits in cache[tid].items()}
                row = {"test_id": tid, "expected": sorted(expected)}
                for name, hits in runs.items():
                    found = list(dict.fromkeys(h.section_id for h, _ in hits))
                    totals[name].append(score(found, expected))
                    row[name] = found
                per_case.append(row)
            means = {n: dict(zip(("precision", "recall", "mrr"), (round(sum(x) / len(x), 3) for x in zip(*v))))
                     for n, v in totals.items()}
            report[f"{group}@{k}"] = {"k": k, "cases": per_case, "mean": means}
            print(f"\n{group}  k={k}")
            for n, m in means.items():
                print(f"  {n:9} P={m['precision']:.3f} R={m['recall']:.3f} MRR={m['mrr']:.3f}")
            for r in per_case:
                print("  ", r["test_id"], r["expected"], "\n      basic   ", r["basic"], "\n      advanced", r["advanced"])
    (HERE / "retrieval_comparison.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
