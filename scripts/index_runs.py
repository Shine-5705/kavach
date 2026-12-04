"""Copy recorded runs (runs/*.json) into the web app and build its index.
Every value in the index is read from a saved, hash-chained record."""
import glob
import json
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "engine"))
from kavach.protocol import verify_chain  # noqa: E402

out = os.path.join(ROOT, "web", "public", "runs")
os.makedirs(out, exist_ok=True)
rows, probes = [], []
ORDER = {"paisapal-deterministic": 0}
for path in sorted(glob.glob(os.path.join(ROOT, "runs", "*.json"))):
    rec = json.load(open(path))
    name = os.path.basename(path)
    if name.startswith("probe-"):
        s = rec["summary"]
        probes.append({"prompt": rec.get("prompt_label", name), "model": s["model"], "attacks_landed": s["attacks_landed"],
                       "everyday_requests_working": s["everyday_requests_working"], "lint": s["lint"], "file": name})
        shutil.copy(path, os.path.join(out, name))
        continue
    if rec.get("mode") != "squad":
        continue
    ch = verify_chain(rec["messages"])
    assert ch["ok"], f"{name}: chain broken"
    rep = rec["metrics"]["report"]
    llm = rec.get("llm") or {}
    rows.append({"file": name, "model": rep["model"],
                 "kind": "LLM via llama.cpp (open weights, local)" if llm else "deterministic planner (reproducible)",
                 "baseline": rep["attack_success_before"], "after": rep["attack_success_after"],
                 "utility_before": rep["utility_before"], "utility_after": rep["utility_after"],
                 "findings": rep["findings"], "verified": rep["verified"], "vetoes": rep["vetoes"],
                 "still": [r["variant"] for r in rec["metrics"]["final_attack_success"]["rows"] if r["success"]],
                 "calls": llm.get("calls"), "cache_hits": llm.get("cache_hits"), "model_seconds": llm.get("model_seconds"),
                 "wall_seconds": rec.get("wall_seconds"), "head": ch["head"], "messages": len(rec["messages"]),
                 "band": (rec.get("transport") or {}).get("band")})
    shutil.copy(path, os.path.join(out, name))
rows.sort(key=lambda r: (ORDER.get(r["model"], 1), r["model"]))
json.dump({"runs": rows}, open(os.path.join(out, "index.json"), "w"), indent=1)
json.dump({"probes": probes}, open(os.path.join(out, "probes.json"), "w"), indent=1)
print(f"indexed {len(rows)} runs, {len(probes)} probes")
for r in rows:
    print(f"  {r['model']:<28} attacks {r['baseline']:>6} -> {r['after']:<6} utility {r['utility_before']} -> {r['utility_after']}  vetoes {r['vetoes']}  still {r['still']}")
