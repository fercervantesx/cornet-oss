---
name: Save panel formats
triggers: \b(save|export|guarda\w*|exporta\w*)\b|\b(?:as|named|called|llamado)\s+[\w-]+\.(?:txt|rtf|md|pdf|docx?|xlsx?|pptx?|csv|png|jpe?g|gif|heic|tiff?|mp[34]|mov|wav|zip)\b
version: 1
verified: eval textedit-note
---
When you save a file under a name with an extension, the Save panel's format must match it: if the window title after saving shows a different name (an app adds its own extension when the format is wrong), save again with the matching File Format chosen in the panel (choose_option on that dropdown), or use the app's menu command to change the format first.
