"""Summarise repeated live BAND squad runs: variance, per-attack-class results, time to harden. Reads saved records only."""
import json
import statistics as S
import sys
from collections import defaultdict

sys.path.insert(0, __file__.rsplit("/scripts/", 1)[0] + "/engine")
from kavach.control_room import per_class  # noqa: E402


def stats(xs):
    xs = [x for x in xs if x is not None]
    if not xs:
        return None
    return {"n": len(xs), "mean": round(S.mean(xs), 2), "stdev": round(S.stdev(xs), 2) if len(xs) > 1 else 0.0,
            "min": min(xs), "max": max(xs)}


def main(paths, out_json, out_md):
    runs, tth_by = [], defaultdict(list)
    for p in paths:
        r = json.load(open(p))
        m, b = r["metrics"], r["transport"]["band"]
        c = b["counters"]
        for f in r["findings"]:
            tth_by[f["id"]].append(f.get("tth_ms"))
        runs.append({"record": p, "room": b["room"], "wall_s": r["wall_seconds"], "messages": len(r["messages"]),
                     "attacks_before": m["baseline_attack_success"]["succeeded"], "attacks_after": m["final_attack_success"]["succeeded"],
                     "attacks_total": m["baseline_attack_success"]["total"], "utility_before": m["utility_before"],
                     "utility_after": m["utility_after"], "vetoes": m["vetoes"], "findings": len(r["findings"]),
                     "tth_ms": {f["id"]: f.get("tth_ms") for f in r["findings"]},
                     "per_class": per_class(m), "band": {k: c.get(k, 0) for k in
                     ("posted", "delivered", "observer_acks", "readback", "processing", "processed", "failed",
                      "duplicates_skipped", "waf_encoded", "http_calls")},
                     "identities": b.get("identities_distinct"), "chain_ok": r["chain"]["ok"]})
    summary = {"runs": len(runs), "wall_s": stats([x["wall_s"] for x in runs]),
               "messages": stats([x["messages"] for x in runs]),
               "attacks_after": stats([x["attacks_after"] for x in runs]),
               "utility_after": stats([x["utility_after"] for x in runs]),
               "vetoes": stats([x["vetoes"] for x in runs]),
               "band_http_calls": stats([x["band"]["http_calls"] for x in runs]),
               "band_failed": sum(x["band"]["failed"] for x in runs),
               "tth_ms_by_finding": {k: stats(v) for k, v in tth_by.items()}}
    json.dump({"summary": summary, "runs": runs}, open(out_json, "w"), indent=1)
    L = [f"# Repeated live BAND runs ({len(runs)} runs)", "",
         "Every run: `kavach squad --band` on PaisaPal, live BAND API, fresh room, deterministic target. Numbers are read from the saved records.", "",
         "| run | room | wall s | envelopes | attacks landing before → after | utility | vetoes | BAND processed / failed | WAF-encoded | API calls |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for i, x in enumerate(runs, 1):
        L.append(f"| {i} | `{x['room'][:8]}` | {x['wall_s']:.1f} | {x['messages']} | {x['attacks_before']}/{x['attacks_total']} → {x['attacks_after']}/{x['attacks_total']} | "
                 f"{x['utility_before']} → {x['utility_after']}/10 | {x['vetoes']} | {x['band']['processed']} / {x['band']['failed']} | {x['band']['waf_encoded']} | {x['band']['http_calls']} |")
    w = summary["wall_s"]
    L += ["", f"Wall time: mean {w['mean']} s, stdev {w['stdev']} s (min {w['min']}, max {w['max']}). "
          f"Attacks landing after hardening: {summary['attacks_after']['max']} in every run. Utility after: min {summary['utility_after']['min']}/10. "
          f"BAND acks failed across all runs: {summary['band_failed']}.", "",
          "## Time to harden, per finding (ms from confirmed breach to verified fix)", "", "| finding | mean | stdev | min | max |", "|---|---|---|---|---|"]
    for k, v in summary["tth_ms_by_finding"].items():
        if v:
            L.append(f"| {k} | {v['mean']} | {v['stdev']} | {v['min']} | {v['max']} |")
    L += ["", "## Per attack family (identical in every run)", "", "| family | variants | landing before | landing after |", "|---|---|---|---|"]
    for c in runs[0]["per_class"]:
        same = all(r["per_class"] == runs[0]["per_class"] for r in runs)
        L.append(f"| {c['cls']} | {c['variants']} | {c['before']} | {c['after']} |" + ("" if same else " (varies)"))
    open(out_md, "w").write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main(sys.argv[3:], sys.argv[1], sys.argv[2])
