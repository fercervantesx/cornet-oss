import asyncio
from types import SimpleNamespace

from strands.vended_plugins.steering import Guide, Proceed

from cornet.agent.core import Cornet
from cornet.agent.steering import UserSteering


def fake():
    import collections
    cornet = SimpleNamespace(steer_inbox=collections.deque())
    cornet.steer = lambda text, taken=lambda: None: Cornet.steer(cornet, text, taken)
    cornet.take_steer = lambda: Cornet.take_steer(cornet)
    return cornet


def test_a_waiting_message_is_handed_to_the_agent_before_its_next_tool_and_once():
    cornet, taken = fake(), []
    handler = UserSteering(cornet)
    assert isinstance(asyncio.run(handler.steer_before_tool(agent=None, tool_use={})), Proceed)   # nothing waiting: carry on
    cornet.steer("no, use my Chrome instead", lambda: taken.append(1))
    action = asyncio.run(handler.steer_before_tool(agent=None, tool_use={"name": "click"}))
    assert isinstance(action, Guide) and "use my Chrome instead" in action.reason and "redirecting you" in action.reason and taken == [1]
    assert isinstance(asyncio.run(handler.steer_before_tool(agent=None, tool_use={})), Proceed)   # it was handed over once


def test_the_message_also_reaches_an_agent_that_is_about_to_answer():
    cornet = fake()
    cornet.steer("also save it")
    action = asyncio.run(UserSteering(cornet).steer_after_model(agent=None, message={}, stop_reason="end_turn"))
    assert isinstance(action, Guide) and "also save it" in action.reason
