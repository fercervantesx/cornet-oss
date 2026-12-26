"""The tools the model is given, as the model sees them: each tool's name, signature and docstring are its instructions, so change
them only on purpose.

Each module here has one builder, tools(cornet), whose tools are closures over one Cornet (agent/core.py) and its state. build()
returns the two lists Cornet registers, in the order the model has always seen them:

- SAFE: tools that only look, speak, point, read or show a page. Both agents get them (the explain agent gets nothing else).
- ACTING: tools that change something. Only the act agent gets them, and every call passes the approval gate (agent/gate.py,
  whose ACTIONS is the same set).

To add a tool: write it in the module of its kind (or a new module listed in MODULES), with @tool and a docstring written for the
model, and add its name to SAFE or ACTING. An acting tool also goes into gate.ACTIONS, and usually runs through cornet.observed()
so the model learns what it did to the screen.
"""

from cornet.agent.toolset import app_controls, apps, browser_control, files, mouse_and_keys, pages, pointing, results, talk, waiting, web_research

MODULES = (talk, pointing, mouse_and_keys, app_controls, browser_control, apps, web_research, pages, results, waiting, files)

SAFE = ("say", "set_goal", "ask_user", "point", "look", "draw", "clear_drawings", "tile_windows", "place_window", "web_search",
        "read_page", "read_app", "read_text", "find_text", "find_menu", "find_control", "point_at", "point_label", "plan", "show_page", "show_result", "wait_until", "generate_image", "show_files", "bring_file", "zip_files",
        "browser_tabs", "browser_snapshot", "browser_text")
ACTING = ("click", "click_label", "double_click", "drag", "open_url", "run_script", "code_task", "browser_open", "browser_switch",
          "browser_click", "browser_fill", "browser_select", "browser_check", "scroll_to", "choose_option", "set_value", "type_text",
          "press_key", "scroll", "open_app", "press_control", "type_into", "run_python", "open_path", "choose_file")


def build(cornet) -> tuple[list, list]:
    """(safe tools, acting tools) for one Cornet."""
    made = {t.tool_name: t for module in MODULES for t in module.tools(cornet)}
    assert set(made) == set(SAFE) | set(ACTING), set(made) ^ (set(SAFE) | set(ACTING))
    return [made[name] for name in SAFE], [made[name] for name in ACTING]
