"""Tools for the conversation itself: speak, say what was understood, ask, plan the steps, look again."""

from strands import tool

from cornet import tracing



def tools(cornet) -> list:
    """These tools, bound to one Cornet (agent/core.py): they read and set its state."""

    @tool
    def set_goal(goal: str) -> str:
        """When the request is only a name or a fragment, say in one sentence what you understood the person wants ("connect the Sonos Ace Ultra
        headphones in Bluetooth"). The end check judges the result against this goal, and the person sees it."""
        cornet.goal = goal.strip()[:240]
        tracing.event("goal", goal=cornet.goal)
        cornet.activity_fn(f"Understood: {cornet.goal}")
        return "noted"

    @tool
    def ask_user(question: str, answer_1: str, answer_2: str, answer_3: str = "") -> str:
        """Ask ONE short question when the request could mean two or more different things and the screen does not settle it. Give two or three
        short answers the person can tap; each must be a full instruction you can follow. Never use it when one reading is clearly most likely:
        do that one. After asking, stop: the answer arrives as the next request."""
        cornet.ask([a for a in (answer_1, answer_2, answer_3) if a.strip()], question)
        return "asked: stop now and wait for the answer"

    @tool
    def say(text: str, language: str = "") -> str:
        """Give the user your answer, all of it: it is spoken aloud when they spoke to you, and shown as text on the card when they typed (then it can be as long as it needs, a draft included). Text you write outside this tool is never shown. language is the language the text is written in: en or es."""
        cornet._tell(text, language)
        return "said"

    @tool
    def look() -> str:
        """Ask for a fresh screenshot after an action, so you can see the result before continuing."""
        cornet.looked = True
        cornet.acted_since_look = False
        cornet.runner.cancel(after_current_tools=True)  # the turn ends here; the next one carries the new screen
        return "you will see the updated screen next"

    @tool
    def plan(steps: list[str], done: int = 0) -> str:
        """For a task that needs more than a couple of actions, write its steps first (short phrases), then call plan
        again with done set to how many are finished after each step. The user sees the progress. A long plan is
        shown to the user for one approval before you act; if they decline, do not act."""
        cornet.plan = [str(s) for s in steps]
        cornet.progress_fn(cornet.plan, max(0, min(int(done), len(cornet.plan))))
        return "plan noted"

    return [set_goal, ask_user, say, look, plan]
