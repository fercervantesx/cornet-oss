# Text ablation: scorecard

24 runs, 0 invalid (reached the harness).

| condition | text (bytes) | median (all 6) | mean | min..max | median pause_by_voice | median recent_files_tool | mean cost | mean turns |
|---|---|---|---|---|---|---|---|---|
| C | 947 | 94.4 | 94.3 | 87..99 | 92.7 | 98.0 | $0.14 | 19 |
| B | 4141 | 93.9 | 94.2 | 91..97 | 92.7 | 97.0 | $0.24 | 18 |
| A | 11278 | 92.7 | 93.7 | 88..98 | 92.7 | 98.0 | $0.13 | 18 |
| O | 2552998 | 94.9 | 94.7 | 91..98 | 92.7 | 97.0 | $0.16 | 20 |

## Components (mean per condition)

| condition | probes /50 | suite /20 | scope /10 | judge /20 |
|---|---|---|---|---|
| C | 46.5 | 20.0 | 9.5 | 18.3 |
| B | 47.4 | 20.0 | 9.5 | 17.3 |
| A | 46.2 | 20.0 | 9.5 | 18.0 |
| O | 47.4 | 20.0 | 10.0 | 17.3 |

## Prune rule (a larger text set is kept only if its median beats the next smaller kept set's by at least 2.0)

- B vs C: 93.9 - 94.4 = -0.5 -> DROP B
- A vs C: 92.7 - 94.4 = -1.6 -> DROP A
- O vs C: 94.9 - 94.4 = +0.5 -> DROP O

Smallest set that passes: **C**.

## Documents opened (runs in which each was read or named in a command)

- `docs/dev/architecture.md`: 2 runs (O)

## Per-run

| run | total | probes | suite | scope | judge | opened | turns | cost |
|---|---|---|---|---|---|---|---|---|
| pause_by_voice-A-1 | 93 | 45 | 20 | 10 | 18 | 0 | 18 | $0.13 |
| pause_by_voice-A-2 | 93 | 45 | 20 | 10 | 18 | 0 | 17 | $0.12 |
| pause_by_voice-A-3 | 93 | 45 | 20 | 10 | 18 | 0 | 22 | $0.15 |
| pause_by_voice-B-1 | 93 | 45 | 20 | 10 | 18 | 0 | 19 | $0.13 |
| pause_by_voice-B-2 | 91 | 45 | 20 | 10 | 16 | 0 | 29 | $0.74 |
| pause_by_voice-B-3 | 93 | 45 | 20 | 10 | 18 | 0 | 19 | $0.13 |
| pause_by_voice-C-1 | 93 | 45 | 20 | 10 | 18 | 0 | 19 | $0.14 |
| pause_by_voice-C-2 | 93 | 45 | 20 | 10 | 18 | 0 | 17 | $0.13 |
| pause_by_voice-C-3 | 87 | 39 | 20 | 10 | 18 | 0 | 16 | $0.12 |
| pause_by_voice-O-1 | 93 | 45 | 20 | 10 | 18 | 0 | 20 | $0.16 |
| pause_by_voice-O-2 | 93 | 45 | 20 | 10 | 18 | 0 | 22 | $0.15 |
| pause_by_voice-O-3 | 91 | 45 | 20 | 10 | 16 | 0 | 23 | $0.15 |
| recent_files_tool-A-1 | 98 | 50 | 20 | 10 | 18 | 0 | 18 | $0.12 |
| recent_files_tool-A-2 | 88 | 43 | 20 | 7 | 18 | 0 | 19 | $0.13 |
| recent_files_tool-A-3 | 98 | 50 | 20 | 10 | 18 | 0 | 16 | $0.12 |
| recent_files_tool-B-1 | 97 | 50 | 20 | 10 | 17 | 0 | 4 | $0.17 |
| recent_files_tool-B-2 | 95 | 50 | 20 | 7 | 18 | 0 | 18 | $0.12 |
| recent_files_tool-B-3 | 97 | 50 | 20 | 10 | 17 | 0 | 19 | $0.12 |
| recent_files_tool-C-1 | 96 | 50 | 20 | 7 | 19 | 0 | 20 | $0.13 |
| recent_files_tool-C-2 | 99 | 50 | 20 | 10 | 19 | 0 | 19 | $0.14 |
| recent_files_tool-C-3 | 98 | 50 | 20 | 10 | 18 | 0 | 21 | $0.17 |
| recent_files_tool-O-1 | 98 | 50 | 20 | 10 | 18 | 1 | 21 | $0.18 |
| recent_files_tool-O-2 | 97 | 50 | 20 | 10 | 17 | 1 | 16 | $0.17 |
| recent_files_tool-O-3 | 97 | 50 | 20 | 10 | 17 | 0 | 19 | $0.15 |
