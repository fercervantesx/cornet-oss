"""The `#` actions a workflow may end with: finishing steps run by Cornet's own code, in the order written, on the final answer. The model never runs them."""

# name -> (what it does, param: "none" | "optional" | "required", available in this version)
ACTIONS: dict[str, tuple[str, str, bool]] = {
    "send-to-app": ("send the result to your phone", "none", True),
    "notify": ("show a Mac notification", "none", True),
    "copy": ("copy the result", "none", True),
    "save-file": ("save the result as a file", "optional", True),
    "speak": ("read the result aloud", "none", True),
    "email": ("email the result", "required", False),
    "message": ("send the result as a message", "required", False),
    "note": ("add the result to a note", "required", False),
}
