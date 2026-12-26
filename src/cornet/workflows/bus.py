"""How the windows reach the running app: the voice loop sets these when it starts (loop/workflow_runs.py), and the Settings tab and the editor call them. Until then they do nothing."""

from __future__ import annotations

post = None          # post(event: dict): puts an event on the voice loop's queue
notifier = None      # the Notifier (app/notify.py)
stop_jobs = None     # stop_jobs(): stops every running job (the notch's Stop)
open_settings = None  # open_settings(tab="Workflows"): the Settings window on that tab (app/menubar.py)


def run(workflow_id: str, trigger: str = "manual", preview: bool = False, done=None) -> bool:
    """Starts a run now. `done` is a queue that receives the run's record (for a preview). False when the app's loop is not up yet."""
    if post is None:
        return False
    post({"type": "workflow", "id": workflow_id, "trigger": trigger, "preview": preview, "done": done})
    return True


def allow_notifications() -> None:
    if notifier is not None:
        notifier.ensure_permission()
