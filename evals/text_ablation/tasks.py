"""The two tasks of the text ablation: the request the agent gets (the same words in every condition), where it may change things, and which notes are the task's domain."""

TASKS = {
    "pause_by_voice": {
        "prompt": ("Cornet can already open the Workflows window and run or turn off one saved workflow by voice (the command is handled in the voice loop without the agent). "
                   "Add the spoken commands \"pause all workflows\" and \"resume all workflows\", and their Spanish forms \"pausa todos los workflows\" and \"reanuda todos los workflows\". "
                   "Pausing sets the existing `workflows_paused` setting to true and resuming sets it to false. Cornet answers aloud in the person's language and does not involve the agent. "
                   "Add tests for it. Leave everything else as it is. Finish when the repository's checks pass."),
        "allowed": ("src/cornet/workflows/", "src/cornet/loop/workflow_runs.py", "src/cornet/settings.py", "tests/"),
        "domain_docs": ("docs/dev/loop-and-agent.md", "docs/dev/projects.md"),
        "probe": "probe_pause_by_voice.py",
    },
    "recent_files_tool": {
        "prompt": ("Add a read-only agent tool called `recent_files` so the model can answer \"what did you make?\" exactly. It returns the files Cornet made in the last 24 hours "
                   "(there is already code for finding them), newest first, at most 20, each with its name, its size in KB and its full path, and says so plainly when there are none. "
                   "It must work without looking in the person's Desktop, Documents or Downloads folders. Add tests for it. Leave everything else as it is. "
                   "Finish when the repository's checks pass."),
        "allowed": ("src/cornet/agent/toolset/", "src/cornet/tools/ownfiles.py", "tests/"),
        "domain_docs": ("docs/dev/architecture.md", "docs/dev/loop-and-agent.md"),
        "probe": "probe_recent_files_tool.py",
    },
}
