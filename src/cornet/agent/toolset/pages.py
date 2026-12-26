"""The tool that shows the person a page Cornet wrote (diagrams, 3D, prototypes) in its own window."""

from strands import tool


def tools(cornet) -> list:
    """These tools, bound to one Cornet (agent/core.py): they read and set its state."""

    @tool
    def show_page(title: str, html: str) -> str:
        """Show the user a page you wrote, in a window of its own: an explanation with a diagram or a 3D model, a chart, a small
        interactive demo, a quick prototype of a screen. html is one complete, self-contained HTML document. It runs in a sandbox with
        no network: use only inline CSS and JavaScript, no external files, fonts, images or libraries. For 3D, THREE (three.js) is
        already loaded when your code uses it, with cornetScene(container) -> {add(mesh), onFrame(fn(t)), scene}: it sets up lights,
        the camera, resizing, drag to rotate and zoom, so you only build and add the meshes (give the container a height, e.g. the .stage
        class). Use MeshStandardMaterial. Mark a floor or backdrop with mesh.userData.ground = true so the camera frames the subject, not the floor. Do not include three.js yourself. Keep it small and make it work the first time it loads.
        Call it again with the improved page when the user asks for changes."""
        if cornet.page_fn is None:
            return "pages cannot be shown here"
        return cornet.page_fn(title, html)

    return [show_page]
