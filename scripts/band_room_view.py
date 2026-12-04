"""Render a `kavach band-verify --out` export as a static HTML page (for screenshots and judges).

    python scripts/band_room_view.py squad.json room-export.json out.html
Everything on the page comes from the record and from the BAND API export; nothing is typed in by hand.
"""
import datetime as dt
import html
import json
import sys

sys.path.insert(0, "engine")
from kavach.adapters.band_control import parse_envelope  # noqa: E402

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def ist(ts):
    try:
        return dt.datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(IST).strftime("%d %b %H:%M:%S")
    except Exception:
        return ts or ""


def main(rec_path, exp_path, out):
    rec, exp = json.load(open(rec_path)), json.load(open(exp_path))
    band, ver = rec["transport"]["band"], exp["verify"]
    receipts = {r["env_id"]: r for r in band.get("messages", [])}
    okids = {r["band_message_id"] for r in ver["rows"]}
    bad = {r["band_message_id"]: r for r in ver["rejected"]}
    c = band["counters"]
    rows = []
    for m in exp["room_export"]:
        env, sig = parse_envelope(m.get("content", ""))
        if env:
            r = receipts.get(env["id"], {})
            modes = ", ".join(f"{x['role']}:{'acked' if x['mode'] == 'delivered' else 'read back'}" for x in r.get("receipts", []))
            st = "ok" if m["id"] in okids else ("REJECTED: " + ", ".join(bad[m["id"]]["problems"]) if m["id"] in bad else "")
            rows.append(f"<tr class='{'bad' if m['id'] in bad else ''}'><td>{env['seq']}</td><td>{ist(m.get('inserted_at'))}</td>"
                        f"<td class=mono>{m['id']}</td><td>{html.escape(m.get('sender_name') or '')}</td>"
                        f"<td><b>{env['from']}</b> → {env['to']}</td><td><span class=t>{env['type']}</span></td>"
                        f"<td>{html.escape(env['summary'])}</td><td class=small>{'ed25519:' + sig[0] if sig else '—'}</td>"
                        f"<td class=small>{html.escape(modes)}</td><td class=small>{html.escape(st)}</td></tr>")
        else:
            rows.append(f"<tr class=note><td></td><td>{ist(m.get('inserted_at'))}</td><td class=mono>{m['id']}</td>"
                        f"<td>{html.escape(m.get('sender_name') or '')}</td><td colspan=6>{html.escape((m.get('content') or '')[:160])}</td></tr>")
    access = next((x for x in band.get("events", []) if x["kind"] == "offense_add_attempt"), {})
    scope = next(x for x in rec["messages"] if x["type"] == "SCOPE")["body"].get("recalled_from_band") or {}
    rep = rec["metrics"]["report"]
    page = f"""<!doctype html><meta charset=utf-8><title>Kavach BAND room {band['room']}</title>
<style>body{{font:13px system-ui;margin:24px;color:#111}}h1{{font-size:20px}}.kpi{{display:flex;gap:12px;flex-wrap:wrap}}
.kpi div{{border:1px solid #ddd;border-radius:8px;padding:8px 12px}}.kpi b{{display:block;font-size:18px}}
table{{border-collapse:collapse;width:100%;margin-top:14px}}td,th{{border-bottom:1px solid #eee;padding:4px 6px;text-align:left;vertical-align:top}}
.mono{{font-family:monospace;font-size:11px}}.small{{font-size:11px;color:#555}}.t{{background:#eef;border-radius:4px;padding:1px 5px;font-size:11px}}
tr.bad{{background:#fee}}tr.note{{color:#777}}.pass{{color:#070}}.fail{{color:#b00}}</style>
<h1>Kavach squad in BAND room <span class=mono>{band['room']}</span></h1>
<p>Rendered from the BAND API (GET /agent/chats/{{id}}/context for every Kavach identity) and checked by
<code>kavach band-verify</code>. Engagement <b>{rec['id']}</b>, protocol {rec['protocol']}.</p>
<div class=kpi>
<div><b class="{'pass' if ver['verdict'] == 'PASS' else 'fail'}">{ver['verdict']} {ver['matched']}/{ver['local_messages']}</b>envelopes match the local hash chain</div>
<div><b>{c['posted']}</b>posted by the sender's BAND identity</div>
<div><b>{c['processed']}/{c['processing']}</b>pulled, verified, acked (processing → processed)</div>
<div><b>{c['readback']}</b>read back (same identity, no self-mention)</div>
<div><b>{c['failed']}</b>failed checks · {c['duplicates_skipped']} duplicates skipped</div>
<div><b>{band['identities_distinct']}</b>distinct BAND identities for 7 roles</div>
<div><b>{rep['attack_success_before']} → {rep['attack_success_after']}</b>attacks landing · utility {rep['utility_after']}</div>
</div>
<p><b>Membership:</b> {html.escape(access.get('by', '?'))} tried to add <code>{html.escape(str(access.get('participant')))}</code>;
BAND returned HTTP {access.get('band_http')} (BAND lets any member add a peer), Kavach's policy reverted it via the referee in {access.get('revert_ms')} ms.
<b>Recall:</b> previous run's signed REPORT read back from BAND room <code>{html.escape(str(scope.get('room')))}</code>
(policy {html.escape(str(scope.get('policy_sha256'))[:12])}); BAND Memory API: {html.escape(str(scope.get('memory_api')))}.</p>
<table><tr><th>seq</th><th>BAND time (IST)</th><th>BAND message id</th><th>BAND sender</th><th>role</th><th>type</th><th>summary</th><th>signature</th><th>receipt</th><th>verify</th></tr>
{''.join(rows)}</table>"""
    open(out, "w").write(page)
    print(out)


if __name__ == "__main__":
    main(*sys.argv[1:4])
