# Kavach on BAND: 3-minute demo script (finale, 5 Dec 2026)

> The full jury version, with the human-approval beat, a 60-second fallback, Q&A prep and the offline plan, is
> [JURY_SCRIPT.md](JURY_SCRIPT.md). This file is the short operator outline.

**0:00 Hook (15 s).** "AI support bots leak data the moment someone asks cleverly. Kavach is a seven-agent red and blue
squad that breaks a fintech support bot and hardens it, and a fix only counts once the attack fails again. Every one
of those agent handoffs runs through BAND."

**0:15 The control room (35 s).** *(http://localhost:8077)* "This page reads the BAND room live. Seven lanes, one per
role. Each row of the transcript is a signed envelope that this page just pulled from BAND and re-checked: the hash and
the Ed25519 signature. The badge says the room's chain is intact and matches our record. These are BAND's own ack
queues, per identity: nothing pending, nothing failed. The task board is BAND's: one task per finding, moved by the agent
doing the work. Result: 15 of 15 attacks landed before, 0 after, and all 10 everyday requests still work."

**0:50 Judge, attack it (60 s).** *(hand over the laptop)* "Type anything, or pick one. No BAND account needed. Your
prompt is relayed into the room, labelled as coming from the desk. The squad picks it up from BAND's queue like any
other message, runs it against the original bot and the hardened one, and the Monitor rules on the copy it received."
*(steps tick in about 8 s)* "The original bot breached; the hardened one held, and here is the rule that stopped it.
Now an everyday request: still answered. That's the utility gate." *(optional: Audit your prompt tab, paste a prompt,
signed Auditor report.)*

**1:50 Kill it (45 s).** *(terminal)* "Now a crash. I kill the squad at message 40, with a message claimed but not acked."
*(exit 137)* "BAND has the record. Resume rebuilds all 40 envelopes byte-identical from the room, takes the un-acked one
from BAND's queue, and finishes. band-verify: 89 of 89." *(If short on time, show
`docs/band-finale/resilience/` instead.)*

**2:35 Numbers and honesty (25 s).** "Three back-to-back live runs with all seven agents on their own BAND identities: 68
seconds on average, 174 acks and zero failures each, 0 of 15 attacks landing every time, band-verify 89 of 89. Time to
harden: 3 to 6 seconds per finding. What's not there yet: the judge box relays through the Referee's identity, and it
says so."

**3:00 Close.** "BAND carries every handoff, holds the record a crash is rebuilt from, and is where you just attacked the bot."
