"""The tool that sends a structured answer (a comparison, a few figures) to the person's phone."""

from strands import tool


def tools(cornet) -> list:
    """These tools, bound to one Cornet (agent/core.py): they read and set its state."""

    @tool
    def show_result(spec: dict) -> str:
        """Show a structured answer on the person's phone, when the request came from the phone and the answer is a comparison or a few figures
        (prices side by side, a short list of options). Say the gist aloud as well. spec is {"root": "id", "elements": {"id": {"type", "props", "children"}}}
        with these types only: Card (title, subtitle; has children), Stack (direction row or column, gap; has children), Heading (text, level),
        Text (text, muted), Metric (label, value, note), Table (columns: [text], rows: [[text]]), Badge (text, tone good, warn, bad or neutral), Link (text, https url).
        Only real facts from what you read, texts short. Example: {"root": "c", "elements": {"c": {"type": "Card", "props": {"title": "Speedmaster"}, "children": ["m"]},
        "m": {"type": "Metric", "props": {"label": "Cheapest", "value": "$5,052", "note": "eBay, pre-owned"}}}}"""
        if cornet.result_fn is None:
            return "no phone is connected: give the answer aloud and on the card instead"
        return cornet.result_fn(spec)

    return [show_result]
