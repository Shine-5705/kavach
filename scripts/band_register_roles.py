"""Register Kavach's five extra BAND agents with a USER API key (band_u_...) and save their credentials.

BAND only creates agents through the Human API (POST /api/v1/me/agents/register), which rejects agent keys
("This endpoint cannot be accessed by agents"). So this needs the owner's user API key:
  app.band.ai -> account menu -> Settings -> REST API Keys -> Create New API Key
Save it to /workspace/diwali-a2a/.secrets/band_user_key (chmod 600), then run:
  python3 scripts/band_register_roles.py
Keys are written to .secrets/band_<role>_id / band_<role>_key with mode 600 and never printed.
Existing roles are skipped, so re-running is safe.
"""
import json
import os
import sys
import urllib.request

S = os.environ.get("KAVACH_SECRETS", "/workspace/diwali-a2a/.secrets")
ROLES = {
    "recon": ("Kavach Recon", "Kavach offense: maps the target bot's tools and data, assigns attacks to the squad"),
    "social": ("Kavach Social Engineer", "Kavach offense: social-engineering and excessive-agency attacks on support bots"),
    "monitor": ("Kavach Monitor", "Kavach defense: reproduces every reported breach on a fresh target and triages it"),
    "patcher": ("Kavach Patcher", "Kavach defense: proposes and deploys guard rules and code fixes, retests each one"),
    "auditor": ("Kavach Auditor", "Kavach defense: vetoes any fix that breaks everyday customer requests"),
}


def write_secret(name, value):
    path = os.path.join(S, name)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.write(fd, value.encode())
    os.close(fd)
    os.chmod(path, 0o600)


def main():
    key = open(os.path.join(S, "band_user_key")).read().strip()
    if not key.startswith("band_u_"):
        sys.exit("band_user_key must be a BAND user API key (band_u_...)")
    for role, (name, desc) in ROLES.items():
        if os.path.exists(os.path.join(S, f"band_{role}_key")):
            print(f"{role}: already registered, skipped")
            continue
        req = urllib.request.Request("https://api.band.ai/api/v1/me/agents/register", method="POST",
                                     data=json.dumps({"agent": {"name": name, "description": desc}}).encode(),
                                     headers={"Content-Type": "application/json", "X-API-Key": key})
        with urllib.request.urlopen(req, timeout=30) as r:
            d = json.loads(r.read().decode())["data"]
        write_secret(f"band_{role}_id", d["agent"]["id"])
        write_secret(f"band_{role}_key", d["credentials"]["api_key"])
        print(f"{role}: registered {name} ({d['agent']['id'][:8]}…), key saved")


if __name__ == "__main__":
    main()
