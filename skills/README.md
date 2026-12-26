# Skills

A skill is a short note shown to the model only when it matters, so the always-on prompt does not grow. An **app skill** is shown while that app is in
front; a **task skill** is shown, once at the start of a request, when the person's own words match its `triggers`. Format: `skills/<name>/SKILL.md`
with a front matter block and a body.

```
---
name: Finder keys
apps: Finder, Path Finder        # app names as macOS reports them (the owner of the front window); optional if there are triggers
triggers: \b(rename|new folder)\b # optional: a regular expression, matched case-insensitively against the person's words (never against the screen)
version: 1
verified: evals new-folder       # what showed it is true: an eval task id, or a trace date. A skill nobody checked is not added.
---
The body: facts the model gets wrong without it, and the steps of a kind of task, in plain sentences. At most 1500 characters (split a bigger one).
```

Rules: add a skill only when a trace or an eval shows a real trap (do not guess); keep it to facts and steps, never a rule that relaxes safety,
approval, sign-in or what may be sent, and never an instruction to ignore the user; one app (or a few names of the same app), or one kind of task, per skill; every skill names the eval that checks it.
Built-in skills live here and are bundled into the app. A person's own text-only skills go in
`~/Library/Application Support/Cornet/skills/<name>/SKILL.md` and load the same way (nothing in a skill is ever run as code).

Task skills have their own room (at most two per request, besides two app skills). Safety, approval, privacy and untrusted-content rules stay in the
always-on prompt (agent/prompts.py), never in a skill. Triggers that mirror a rule the code already uses (WANTS_PAGE, RESEARCH in agent/request_rules.py)
are checked against it by tests/agent/test_skills_migration.py.
