"""Counting what a request costs: tokens and model calls of both agents and of the checks, the budget, and the usage line in the
trace."""

from cornet import tracing


MAX_MODEL_CALLS = 30  # ponytail: fixed; model calls (the agent's, the end checks', the commit checks') one request may make, whatever it is doing
EXPLAIN_MODEL_CALLS = 12  # ponytail: fixed; model calls one explanation may make (it only looks, points and speaks)


class UsageMixin:
    """Token and call accounting for Cornet (core.py): reads self.agent, self.explainer, self.spent, self.reported."""

    def _model_tokens(self) -> tuple[int, int, int]:
        """Tokens and model calls used so far by the agent's own loop (the library keeps a running total)."""
        usage = self.agent.event_loop_metrics.accumulated_usage
        spare = getattr(self.explainer, "event_loop_metrics", None)   # the explanation agent spends too
        other = getattr(spare, "accumulated_usage", None) or {}
        return (usage.get("inputTokens", 0) + other.get("inputTokens", 0), usage.get("outputTokens", 0) + other.get("outputTokens", 0),
                self.agent.event_loop_metrics.cycle_count + (getattr(spare, "cycle_count", 0) or 0))

    def _cache_tokens(self) -> tuple[int, int]:
        """Input tokens read from and written to the provider's prompt cache so far (zero for a model that has none)."""
        usage = self.agent.event_loop_metrics.accumulated_usage
        spare = getattr(getattr(self.explainer, "event_loop_metrics", None), "accumulated_usage", None) or {}
        return (usage.get("cacheReadInputTokens", 0) + spare.get("cacheReadInputTokens", 0),
                usage.get("cacheWriteInputTokens", 0) + spare.get("cacheWriteInputTokens", 0))

    def _report_usage(self) -> None:
        """Tells the trace what this request has cost since the last time, so a run's cost is measured, not guessed."""
        now = self._model_tokens()
        base = getattr(self, "base", (0, 0, 0))
        total = {"in": now[0] - base[0] + self.spent["in"], "out": now[1] - base[1] + self.spent["out"], "calls": now[2] - base[2] + self.spent["calls"]}
        delta = {k: total[k] - self.reported[k] for k in total}
        if any(delta.values()):
            cache = self._cache_tokens()
            seen = getattr(self, "cache_seen", (0, 0))
            tracing.event("usage", input=delta["in"], output=delta["out"], calls=delta["calls"],
                          cache_read=cache[0] - seen[0], cache_write=cache[1] - seen[1])   # how much input the cache served and stored: zero everywhere means it is not working
            self.cache_seen = cache
            self.reported = total

    def calls_used(self) -> int:
        """Model calls this request has made so far."""
        return self._model_tokens()[2] - getattr(self, "base", (0, 0, 0))[2] + self.spent["calls"]

    def over_budget(self) -> bool:
        if getattr(self, "unlimited", False) or getattr(self, "run_policy", None):
            return False   # no limit on steps: the person chose it, or this is an unattended run (a workflow). The stop button and Esc still stop it
        return self.calls_used() > (EXPLAIN_MODEL_CALLS if getattr(self, "explaining", False) else MAX_MODEL_CALLS)

    def _add_spent(self, result) -> None:
        try:
            usage = result.metrics.accumulated_usage
            self.spent["in"] += usage.get("inputTokens", 0)
            self.spent["out"] += usage.get("outputTokens", 0)
            self.spent["calls"] += 1
        except Exception:
            pass   # cost accounting must never get in the way
