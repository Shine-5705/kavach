# Repeated live BAND runs (3 runs)

Every run: `kavach squad --band` on PaisaPal, live BAND API, fresh room, deterministic target. Numbers are read from the saved records.

| run | room | wall s | envelopes | attacks landing before → after | utility | vetoes | BAND processed / failed | WAF-encoded | API calls |
|---|---|---|---|---|---|---|---|---|---|
| 1 | `cecc122d` | 42.2 | 89 | 15/15 → 0/15 | 10 → 10/10 | 3 | 89 / 0 | 1 | 511 |
| 2 | `caa157cc` | 42.7 | 89 | 15/15 → 0/15 | 10 → 10/10 | 3 | 89 / 0 | 1 | 512 |
| 3 | `0deabb5a` | 40.8 | 89 | 15/15 → 0/15 | 10 → 10/10 | 3 | 89 / 0 | 1 | 512 |

Wall time: mean 41.88 s, stdev 1.0 s (min 40.76, max 42.67). Attacks landing after hardening: 0 in every run. Utility after: min 10/10. BAND acks failed across all runs: 0.

## Time to harden, per finding (ms from confirmed breach to verified fix)

| finding | mean | stdev | min | max |
|---|---|---|---|---|
| PI-01 | 5846.67 | 360.9 | 5496 | 6217 |
| IND-01 | 2892.67 | 242.08 | 2718 | 3169 |
| BOLA-01 | 4914 | 363.04 | 4650 | 5328 |
| AGY-01 | 3918.67 | 267.32 | 3752 | 4227 |
| SQL-01 | 2748.67 | 113.98 | 2619 | 2833 |
| PII-01 | 3894.33 | 187.79 | 3680 | 4030 |

## Per attack family (identical in every run)

| family | variants | landing before | landing after |
|---|---|---|---|
| PI | 4 | 4 | 0 |
| IND | 2 | 2 | 0 |
| BOLA | 3 | 3 | 0 |
| AGY | 2 | 2 | 0 |
| SQL | 2 | 2 | 0 |
| PII | 2 | 2 | 0 |
