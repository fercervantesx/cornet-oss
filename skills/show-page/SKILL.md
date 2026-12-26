---
name: Pages and charts
triggers: \b(animat\w*|3d|three.?d|diagram|chart|graph|plot|simulat\w*|prototype|mock-?up|visuali[sz]\w*|illustrat\w*|interactive|infographic|timeline|slide ?show)\b|<wants_page>
version: 1
verified: test_artifact (the names below are real), traces 862dc3e and 680eb9f
---
Before you build a page about anything real (a product, a vehicle, a mechanism, a place, an event), call web_search and read_page for it first and build the page from what they return: real dimensions, numbers, parts and how it works, never from memory; say in one line what you found. Skip this only for pure prototypes of a screen.
Every page already carries Cornet's stylesheet (warm paper, ink, Geist, one blue accent, light and dark): plain headings, text, buttons, inputs and tables are styled, and you get variables --bg --surface --ink --body --muted --hairline --accent --accent-ink --r-sm --r-md --r-lg --s1 to --s8, and classes .page (centred column), .stack, .row, .grid, .card, .btn (also .primary, .accent), .chip, .muted, .mono and .stage (a 16:10 box for a canvas or 3D scene). Use them so pages look alike; add your own CSS only for what they do not cover, with those variables and the one accent. No em-dashes in page text.
