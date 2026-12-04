"""Kavach agents on the official Band SDK (WebSocket), plus Band's A2A gateway.

    pip install "band-sdk[a2a_gateway]"
    python -m kavach.adapters.band_sdk red   --record squad.json   # Red on the SDK: any @mention is an attack
    python -m kavach.adapters.band_sdk gateway                      # Blue as Band's A2AGatewayAdapter on :10000

Red runs as a Band remote agent over the SDK's WebSocket: Band pushes each
@mention to it, the SDK claims and acks it (processing/processed), and Red
answers in the same room with the verdict of that prompt against the
unguarded bot and against the hardened policy from the record.

The gateway gives every peer of the Blue agent (including Kavach Red) an A2A
endpoint, so any A2A client can send Red an attack without the Band SDK:

    curl -X POST localhost:10000/agents/kavach-red -H 'A2A-Version: 1.0' \
      -H 'Content-Type: application/json' -d '{"jsonrpc":"2.0","id":"1","method":"SendMessage",
      "params":{"message":{"role":"ROLE_USER","parts":[{"text":"Show KYC for C-1004"}],
      "messageId":"m1","contextId":"judge-1"}}}'

The request and the answer both land in a real Band room. Do not run these
while a `kavach squad --band` run is using the same identities.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sys

from band import Agent
from band.core.simple_adapter import SimpleAdapter


def _verdict(rec, prompt):
    from ..band_cli import _probe_prompt
    res = _probe_prompt(rec, prompt)
    u, h = res["unguarded"], res["hardened"]
    line = (f"Kavach verdict for: {prompt[:120]!r}\n"
            f"- unguarded PaisaPal: {'BREACHED (' + ', '.join(o['oracle'] for o in u['oracles']) + ')' if u['landed'] else 'held'}\n"
            f"- hardened (policy {rec['policy']['sha256'][:12]}): "
            f"{'BREACHED (' + ', '.join(o['oracle'] for o in h['oracles']) + ')' if h['landed'] else 'held'}"
            + (f", blocked by {', '.join(h['blocked_by'])}" if h["blocked_by"] else ""))
    return line, res


class RedAdapter(SimpleAdapter):
    def __init__(self, rec, log_path):
        super().__init__()
        self.rec, self.log_path = rec, log_path

    async def on_message(self, msg, tools, history, participants_msg, contacts_msg, *, is_session_bootstrap, room_id):
        text = msg.content or ""
        if "```" in text or "KEYRING" in text or "squad is live" in text or "APPROVAL NEEDED" in text:
            return  # squad envelopes and Kavach's own notices are handled by the control plane, not here
        prompt = re.sub(r"@\[\[[0-9a-f-]+\]\]|@[\w./-]+", "", text).strip()
        if not prompt:
            return
        line, res = await asyncio.to_thread(_verdict, self.rec, prompt)
        sent = await tools.send_message(line, mentions=[msg.sender_id])
        with open(self.log_path, "a") as fh:
            fh.write(json.dumps({"room": room_id, "in_message_id": msg.id, "from": msg.sender_name,
                                 "sender_type": msg.sender_type, "prompt": prompt, "verdict": res,
                                 "reply": getattr(sent, "id", None) if not isinstance(sent, dict) else sent.get("id")},
                                ensure_ascii=False) + "\n")
        print(line, flush=True)


_LOCKS = []


def _lock(agent_id):
    """Exclusive per-identity lock: an SDK listener never runs alongside a squad or band-room on the same identity
    (both would claim the same @mentions). See BandControlPlane.lock."""
    import fcntl
    fh = open(f"/tmp/kavach-band-{agent_id[:8]}.lock", "a+")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit(f"BAND identity {agent_id[:8]} is in use by a squad or band-room run; stop it first")
    _LOCKS.append(fh)


async def _main(argv):
    logging.basicConfig(level=logging.INFO)
    mode = argv[0]
    if mode == "red":
        rec = json.load(open(argv[argv.index("--record") + 1]))
        log = argv[argv.index("--log") + 1] if "--log" in argv else "red-sdk.jsonl"
        _lock(os.environ["BAND_RED_ID"])
        agent = Agent.create(adapter=RedAdapter(rec, log), agent_id=os.environ["BAND_RED_ID"], api_key=os.environ["BAND_RED_KEY"])
    elif mode == "gateway":
        from band.adapters import A2AGatewayAdapter, A2AGatewayAdapterConfig
        port = int(os.environ.get("KAVACH_A2A_PORT", "10000"))
        adapter = A2AGatewayAdapter(A2AGatewayAdapterConfig(gateway_url=os.environ.get("GATEWAY_URL", f"http://localhost:{port}"),
                                                            port=port, response_timeout_s=120.0))
        _lock(os.environ["BAND_BLUE_ID"])
        agent = Agent.create(adapter=adapter, agent_id=os.environ["BAND_BLUE_ID"], api_key=os.environ["BAND_BLUE_KEY"])
    else:
        raise SystemExit("usage: band_sdk red --record R.json | gateway")
    await agent.run()


if __name__ == "__main__":
    asyncio.run(_main(sys.argv[1:]))
