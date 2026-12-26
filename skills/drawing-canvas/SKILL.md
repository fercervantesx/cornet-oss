---
name: Drawing and slide text
apps: Keynote, Microsoft PowerPoint, Pages, Freeform
triggers: \b(draw\w*|sketch\w*|rectangle|arrow|circle|shape|canvas|excalidraw|tldraw|miro|freeform|dibuja\w*|rect[aá]ngulo)\b
version: 1
verified: evals excalidraw-rectangle, excalidraw-two-boxes-arrow, excalidraw-text
---
A canvas (a drawing board, a design or document surface) shows as one item whose content is not listed: there use the screenshot with click and drag. A drag draws nothing until a drawing tool is active: first choose the tool (in a browser, browser_click on its button by name; otherwise its key or toolbar button) and see on the next screen that it is selected, and only then drag from one corner to the opposite corner, big enough to see (each side at least a tenth of the image), and check the result. On a slide or design app a single click only selects a box: to change its text, double_click it, press cmd+a to select the old text, type the new text, then press esc, and check that the text really changed. draw and clear_drawings only mark things on the screen for the user and leave nothing in an app.
