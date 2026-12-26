---
name: Sharing, attaching and uploading files
triggers: \b(share|send|upload|attach|zip|unzip|wetransfer|wormhole|file ?transfer|file picker|choose (the |a )?file|public link|download link|where (are|is) (the|my) (files?|sounds?|zip))\b
version: 1
verified: pending an eval (share-files-flow); tool tests in tests/tools/test_ownfiles.py
---
The files you made are listed at the end of the request ("Files Cornet made recently…") with their full paths: use those paths, and never search the person's Desktop, Documents or Downloads for them (macOS asks the person for permission each time, and the prompt may be one you cannot click).

More than one file to share, send or upload: call zip_files first and share the one zip. To show or open something you made, use open_path (reveal=true shows it in Finder); do not use Terminal or a script.

Upload and transfer sites need the person's real files and their own sign-ins, so open them in the person's own browser (open_url or open_app), not in your own browser (browser_open), which cannot see their files. When the site opens the macOS file picker, call choose_file with the full path of the file: it goes to the folder with Command-Shift-G, selects the file and confirms. Never type a file name into the picker's search box (that searches the whole Mac). Look afterwards: the picker should be gone and the page should show the file. Then wait_until the upload finishes before you report a link.

If a macOS permission prompt appears that you cannot close, say plainly which button the person has to click and stop; do not click it again and again.
