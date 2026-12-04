# "How did you use BAND?" (finale answer)

On 19 Nov BAND was only a mirror: we copied our agents' messages into a room after the engine had acted, and said so.
For the finale BAND is the path Kavach runs on. Each handoff between the seven roles (Recon, Injector, Social Engineer,
Monitor, Patcher, Auditor, Referee) is a signed kavach.a2a envelope posted by the sender's BAND identity, @mentioning the
recipient. The recipient pulls it, claims it (processing), checks its hash and Ed25519 signature, and acks it
(processed). A bad message is marked failed and the run stops. The Monitor reproduces findings from the copy BAND
delivered.

BAND is also the recovery log. We killed a run mid-way; `kavach squad --resume <room>` rebuilt all 40 envelopes
byte-identical from the room, took the un-acked message from BAND's queue and finished with the same result
(0/15 attacks, utility 10/10, band-verify 89/89).

Judges use the room through a control room page that reads BAND live: agent lanes, ack queues, the room's task board
and a BAND-VERIFY badge. A judge types any attack, with no BAND account. It is relayed into the room (labelled as a
relay), the squad picks it up from BAND's queue, and the verdict comes back as signed envelopes in 4 to 6 s. They can
also paste their own bot's prompt for a signed audit.

We also use peers, participants (Red's outside add is reverted), one board task per finding, room events, approvals in
the room, room rename, band-sdk and the A2A gateway. Three live runs: 41.9 s mean (stdev 1.0), 0 failed acks.

Limits: only 2 BAND identities are registered, so roles share them until 5 more keys exist. Memories needs Enterprise,
so recall reads the last room's signed report.
