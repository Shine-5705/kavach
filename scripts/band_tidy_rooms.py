"""Rename stray Kavach test rooms to "[archive] ..." so the judge room stands out. Reversible (rename only).
Keeps any room whose id appears under docs/ (evidence) or in --keep. Dry run unless --apply."""
import argparse
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine"))
from kavach.adapters.band_control import BandControlPlane  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--keep", default="")
ap.add_argument("--apply", action="store_true")
a = ap.parse_args()
root = os.path.join(os.path.dirname(__file__), "..")
txt = subprocess.run(["grep", "-rhoE", "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", "docs", "README.md", "FINALE.md"],
                     cwd=root, capture_output=True, text=True).stdout
keep = set(txt.split()) | {k.strip() for k in a.keep.split(",") if k.strip()}
keep_prefix = {k[:8] for k in keep}
cp = BandControlPlane.from_env()
seen = {}
for role in ("referee", "injector"):
    page = 1
    while True:
        _, d = cp._call(role, "GET", f"/api/v1/agent/chats?page={page}")
        for c in d.get("data", []):
            seen.setdefault(c["id"], (role, c))
        if page >= (d.get("metadata") or {}).get("total_pages", 1):
            break
        page += 1
for rid, (role, c) in sorted(seen.items(), key=lambda x: x[1][1].get("inserted_at", "")):
    t = c.get("title") or ""
    if rid[:8] in keep_prefix or t.startswith("[archive]"):
        print("keep   ", rid[:8], t)
        continue
    new = ("[archive] " + t)[:120] if t else "[archive] Kavach test room"
    if a.apply:
        st, _ = cp._call(role, "PATCH", f"/api/v1/agent/chats/{rid}", {"chat": {"title": new}}, ok=(200, 403, 404))
        print("renamed" if st == 200 else f"skip {st}", rid[:8], new)
    else:
        print("would  ", rid[:8], new)
