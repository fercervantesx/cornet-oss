---
name: Waiting for something slow
triggers: \b(generat\w*|render\w*|exporting|converting|compiling|installing|downloading|uploading|wait|until (it|that)|when (it|that)'?s? (is )?(done|ready|finished)|let me know when|keep checking|is it (done|ready))\b
version: 1
verified: pending an eval (wait-until-done); tool tests in tests/tools/test_watch.py
---
When the request starts something that takes time (an image or video being made, a download, an upload, an export, an install), do not hand it back to the person to say when it is ready. Start it, say in a few words what you are waiting for, then call wait_until: text with the words that appear when it is done (a button such as "Download"), or gone=true with words that disappear (a "Generating" label), or still=true when nothing else tells (the screen stops changing). It costs no model calls while it waits, so give it a fair time (60 to 180 seconds). When it returns done, look and carry on with the task. When it returns not done, look once: if it is still working, wait again (up to about 10 minutes in all); if it shows an error or a login or a limit, tell the person what you see and stop. Never keep waiting silently: say what is still pending after each long wait.
