"""A message the person types while Cornet is working reaches the running agent, as Strands steering (a SteeringHandler plugin).

The message waits in Cornet.steer_inbox. At the agent's next step (before a tool runs, or when it is about to answer) the handler cancels that step and
hands the agent the message as guidance: the agent keeps its whole context and changes course in the same request, instead of being stopped and restarted.
A message the agent never took (the request ended first) is sent as an ordinary request by the card."""

from strands.vended_plugins.steering import Guide, Proceed, SteeringHandler

from cornet import tracing

NOTE = ('The person sent a new message while you were working: "{}". They are redirecting you. Do not carry on with what you were about to do unless the '
        "message asks for it; follow the message, using what you have already seen.")


class UserSteering(SteeringHandler):
    name = "user-steering"

    def __init__(self, cornet) -> None:
        super().__init__(context_providers=[])
        self.cornet = cornet

    def _guidance(self):
        text = self.cornet.take_steer()
        if text is None:
            return None
        tracing.event("steer", text=text[:120])
        return Guide(reason=NOTE.format(text[:500]))

    async def steer_before_tool(self, *, agent, tool_use, **kwargs):
        return self._guidance() or Proceed(reason="no new message from the person")

    async def steer_after_model(self, *, agent, message, stop_reason, **kwargs):
        return self._guidance() or Proceed(reason="no new message from the person")
