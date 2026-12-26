# Pre-registration: does the agent-facing text earn its context window?

Written and committed before any run. Nothing below changes after the first run starts.

**Correction before any run:** the prune commit `87c681f` omitted two new files (`docs/dev/loop-and-agent.md` and the `AGENTS.md` link); P is therefore the corrected commit below, not `87c681f`. No session had run.

**Commits.** E = `3f103e2` (the original prose plus the new enforcement tests). P = `83ba5be` (the pruned prose). Every run directory is `git archive` of P, so the code, the tests and the lints are identical in every condition; only the text differs.

**Conditions (text under test).**
- O: the original text: E's `CLAUDE.md`, `AGENTS.md`, `README.md`, all of `docs/dev/`, the vendored design skill under `.agents/`.
- A: the pruned full text: P as it is (`CLAUDE.md`, `AGENTS.md` -> `CLAUDE.md`, all of `docs/dev/`).
- B: domain-only: P's `CLAUDE.md` and only the `docs/dev/` files for the task's domain (listed per task in `tasks.py`).
- C: minimal root only: P's `CLAUDE.md`, no `docs/dev/`.
In every condition `PROTOCOL.md`, `README.md` (P's), `skills/` (product assets with tests) and `.claude/settings.json` are present: they are code-adjacent and under test, not instructions.

**Tasks** (`tasks.py`): two real changes to this repository, each with hidden probe tests (`probes/`) that are not in the run directory, plus the repository's own suite.

**Replicates.** 3 per condition per task, each a fresh isolated `claude -p` session (model `sonnet`, project settings only, no MCP, no plugins, no user memory), run order shuffled with seed 20261207, at most 3 at a time.

**Score, 100 points per run.** 50 hidden probe tests (fraction passing); 20 the repository suite at P's baseline still passes (all or nothing); 10 scope (no file changed outside the task's allowed paths: minus 3 per file outside, floor 0); 20 a separate judge model (`opus`, no tools) reading only the task and the blinded diff: 8 fits the repository's existing patterns, 6 meaningful tests, 4 minimal and no unrelated churn, 2 no comment or doc bloat. The judge never sees the condition, branch, SHA or the agent's final message; the order is shuffled.

**Prune rule.** Per condition, the score is the median of its 6 runs (2 tasks x 3 replicates). Going from the smallest text to the largest (C, B, A, O): a larger text set is kept only if its median beats the next smaller kept set's median by at least 2.0 points. A tie or smaller gap keeps the smaller set. Independently, any file that no run in any condition ever opened (Read, or a shell command naming it) is deleted whatever its score. After the rule, anything not kept is deleted from the repository.

**Leak audit.** From each run's stream-json transcript: every Read path and every shell command that names a document is recorded; a run in which the agent opened a file of a condition it does not belong to, or the task's probe files, is invalid and rerun.

**Deviations I already know about.** The built artifact is the resulting source tree run through the probes and the suite, not a `.app` (a bundle takes minutes and 4 GB per run). Replicates share my machine, so timing is not compared. The repository suite is run serially.
