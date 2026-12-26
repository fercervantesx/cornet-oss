from types import SimpleNamespace

from cornet.agent import hindsight_memory


def test_the_explanation_agent_may_recall_but_not_retain():
    found = [SimpleNamespace(tool_name="hindsight_retain"), SimpleNamespace(tool_name="hindsight_recall")]
    assert [t.tool_name for t in hindsight_memory.recall_only(found)] == ["hindsight_recall"]


def test_without_the_package_or_server_the_request_goes_on_with_no_memory_tools(monkeypatch):
    import hindsight_strands

    def broken(**kw):
        raise ConnectionError("no server")
    monkeypatch.setattr(hindsight_strands, "create_hindsight_tools", broken)
    assert hindsight_memory.tools("http://localhost:1") == []
