"""Settings > Model: how Cornet thinks. A model on this Mac (and downloading it), Google Gemini with the person's own key, or another
provider with the person's own key: Anthropic Claude, OpenAI, OpenRouter, or a server with an OpenAI-compatible API (LM Studio, vLLM...)."""

import threading

import objc
from AppKit import NSComboBox, NSMakeRect, NSView, NSWorkspace
from Foundation import NSURL
from PyObjCTools import AppHelper

from cornet.agent import chatgpt_auth, local_model
from cornet.app.settings_window.core import SettingsWindow
from cornet.app.settings_window.widgets import caption, CONTROL_H, FULL_W, label, popup, push_button, secure_field, Stack, text_field, text_height
from cornet.errors import provider_refusal, UserError
from cornet.keys import get_key, set_key
from cornet.loop.providers import check_key, GEMINI_KEY_PAGE, KEY_PAGES
from cornet.settings import PROVIDER_EXAMPLES, PROVIDERS, load_settings

GEMINI_MODELS = [("Gemini Flash-Lite (quick, uses less of your limit)", "gemini-flash-lite-latest"),
                 ("Gemini Flash (better at hard tasks)", "gemini-flash-latest")]
CLAUDE_MODELS = ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"]   # until Anthropic's own list is fetched (Save key); typing another is allowed
OTHER = ("anthropic", "openai", "openrouter", "custom")   # each has a key of its own (custom: a server address, and a key only if it wants one)
HINTS = {"anthropic": "Claude. Your screenshots and what you ask go to Anthropic, under your own key.",
         "openai": "OpenAI. Your screenshots and what you ask go to OpenAI, under your own key. Use a model that accepts pictures.",
         "openrouter": "Many models behind one key (Claude, GPT, Gemini, open models). Your screenshots go to OpenRouter and to the company that makes the model. Use a model that accepts pictures.",
         "custom": "LM Studio (http://localhost:1234/v1), vLLM, Groq, DeepSeek and other servers with an OpenAI-compatible API. Cornet sends "
                   "screenshots, so the model must accept pictures. A server on this Mac keeps everything here; any other address receives them."}
SIGN_IN = chatgpt_auth.SIGN_IN
CHATGPT_NOTE = ("Uses the AI in your ChatGPT plan: no key. Your screenshots and what you ask go to OpenAI, under your ChatGPT account's terms and limits; what Cornet uses "
                "shows in ChatGPT under Settings > Usage. Cornet never sees your ChatGPT password or your conversations. OpenAI offers this to open-source apps as a preview and "
                "may change it.")
SIGNED_OUT = "Signed out. ChatGPT still lists Cornet under Settings > Security and login > Login connections until you disconnect it there."
PLACEHOLDERS = {"openai": "Model (after you save your key, pick one)", "openrouter": "Model (after you save your key, pick one)", "custom": "The model's name on the server"}


def popup_code(settings: dict) -> str:
    """The provider popup's entry for saved settings: a model on this Mac is its engine's entry ("local:<engine>")."""
    if settings.get("provider") == "local":
        return f"local:{local_model.find(settings.get('model_id', '')).engine}"
    return settings.get("provider", "")


def key_status(provider: str) -> str:
    if get_key(provider):
        return "Key saved in your Mac's Keychain"
    return "No key needed for a server on this Mac" if provider == "custom" else "No key yet"


class SettingsWindow(objc.Category(SettingsWindow)):
    """Settings > Model."""

    @objc.python_method
    def current_code(self) -> str:
        """The provider the popup shows ("" when none is chosen yet)."""
        choice = self.provider_popup.indexOfSelectedItem()
        return PROVIDERS[choice][1] if choice >= 0 else ""

    @objc.python_method
    def update_provider_section(self, preferred: str | None = None):
        code = self.current_code()
        local, gemini, other, chatgpt = code.startswith("local:"), code == "gemini", code in OTHER, code == "chatgpt"
        for view in (self.model_title, self.model_popup, self.refresh_button, self.model_status, self.engine_note, self.get_engine_button,
                     self.engine_key_title, self.engine_key_field, self.save_engine_key_button, self.engine_key_status):
            view.setHidden_(not local)
        for view in (self.key_title, self.key_field, self.save_key_button, self.get_key_button, self.key_status, self.gemini_model_popup, self.gemini_note):
            view.setHidden_(not gemini)
        for view in (self.other_key_title, self.other_key_field, self.other_save_button, self.other_status, self.other_model_title,
                     self.model_combo, self.other_note):
            view.setHidden_(not other)
        for view in (self.chatgpt_title, self.chatgpt_status, self.chatgpt_in_button, self.chatgpt_out_button, self.chatgpt_usage_button, self.chatgpt_model_title,
                     self.chatgpt_popup, self.chatgpt_note):
            view.setHidden_(not chatgpt)
        self.base_title.setHidden_(code != "custom")
        self.base_field.setHidden_(code != "custom")
        self.other_get_button.setHidden_(code not in KEY_PAGES)
        if local:
            self.show_engine(code.partition(":")[2], preferred)
        elif gemini:
            self.key_status.setStringValue_(key_status("gemini"))
        elif chatgpt:
            self.show_chatgpt(self.chatgpt_state)   # what is known now; the Keychain is asked in the background
            self.refresh_chatgpt(preferred)
        elif other:
            self.other_status.setStringValue_(key_status(code))
            self.other_note.setStringValue_(HINTS[code])
            self.other_key_field.setPlaceholderString_("Paste your key" if code != "custom" else "Key (optional)")
            self.other_key_title.setStringValue_("Your key" if code != "custom" else "Your key (optional)")
            self.model_combo.setPlaceholderString_(PLACEHOLDERS.get(code, ""))
            if code == "anthropic" and not self.model_combo.numberOfItems():
                self.model_combo.addItemsWithObjectValues_(CLAUDE_MODELS)
            self.place_other()

    @objc.python_method
    def place_other(self):
        """The rows of the other providers, from the top of the section down. A server address is only for a custom server, so the
        rows below it move up when it is not shown."""
        code = self.current_code()
        s = Stack(self.model_view)
        s.top = self.other_top
        if code == "custom":
            s.add(self.base_title, 16, gap=4)
            s.add(self.base_field, CONTROL_H)
        s.add(self.other_key_title, 16, gap=4)
        s.with_button(self.other_key_field, self.other_save_button)
        if code in KEY_PAGES:
            s.buttons(self.other_get_button)
        s.add(self.other_status, self.other_status_h)
        s.add(self.other_model_title, 16, gap=4)
        s.add(self.model_combo, CONTROL_H)
        s.add(self.other_note, self.other_note_h)

    def providerPicked_(self, sender):
        code = self.current_code()
        saved = load_settings()
        self.model_combo.removeAllItems()   # the models listed were another provider's
        self.model_combo.setStringValue_(saved["model_id"] if code == popup_code(saved) else PROVIDER_EXAMPLES.get(code, ""))
        self.base_field.setStringValue_(saved.get("base_url", ""))
        self.update_provider_section(saved["model_id"] if code == popup_code(saved) else None)

    @objc.python_method
    def load_model_values(self, settings: dict) -> None:
        codes = [code for _, code in PROVIDERS]
        chosen = popup_code(settings)
        self.provider_popup.selectItemAtIndex_(codes.index(chosen) if chosen in codes else -1)
        ids = [model for _, model in GEMINI_MODELS]
        self.gemini_model_popup.selectItemAtIndex_(ids.index(settings["model_id"]) if settings["model_id"] in ids else 0)
        self.model_combo.removeAllItems()
        self.model_combo.setStringValue_(settings["model_id"] if settings["provider"] in OTHER else "")
        self.base_field.setStringValue_(settings.get("base_url", ""))
        self.update_provider_section(settings["model_id"])

    @objc.python_method
    def model_settings(self) -> dict:
        """The provider and model the window chooses; nothing while no provider is chosen yet, so what is saved stays."""
        code = self.current_code()
        if code.startswith("local:"):   # the engine's entry: the model chosen in its list (provider "local" is what is saved)
            model = self.selected_model()
            return {"provider": "local", "model_id": model.id} if model else {}
        if code == "gemini":
            return {"provider": "gemini", "model_id": GEMINI_MODELS[max(0, self.gemini_model_popup.indexOfSelectedItem())][1]}
        if code == "chatgpt":
            saved = load_settings()
            index = self.chatgpt_popup.indexOfSelectedItem()
            return {"provider": "chatgpt", "model_id": self.chatgpt_slugs[index] if 0 <= index < len(self.chatgpt_slugs) else saved["model_id"] if saved["provider"] == "chatgpt" else ""}
        if code in OTHER:
            chosen = {"provider": code, "model_id": str(self.model_combo.stringValue()).strip()}
            if code == "custom":
                chosen["base_url"] = str(self.base_field.stringValue()).strip()
            return chosen
        return {}

    def saveKey_(self, sender):
        key = str(self.key_field.stringValue()).strip()
        if not key:
            return
        try:
            set_key("gemini", key)
        except Exception as problem:   # shown in the window, not raised
            self.key_status.setStringValue_(f"Could not save the key: {problem}")
            return
        self.key_field.setStringValue_("")   # the key lives in the Keychain, not in the window
        self.key_status.setStringValue_(key_status("gemini"))

    def getKey_(self, sender):
        NSWorkspace.sharedWorkspace().openURL_(NSURL.URLWithString_(GEMINI_KEY_PAGE))

    def saveOtherKey_(self, sender):
        """Checks the key (and the server's address) with the provider and lists its models; the key is kept only when the provider accepts it."""
        code = self.current_code()
        key = str(self.other_key_field.stringValue()).strip()
        base = str(self.base_field.stringValue()).strip()
        if code == "custom" and not base:
            self.other_status.setStringValue_("Type the server's address first, for example http://localhost:1234/v1.")
            return
        if code != "custom" and not key:
            self.other_status.setStringValue_("Paste your key first.")
            return
        self.other_status.setStringValue_("Checking…")

        def work():
            models, problem = check_key(code, key, base)
            AppHelper.callAfter(self.other_checked, code, key, models, problem)

        threading.Thread(target=work, daemon=True).start()

    def saveEngineKey_(self, sender):
        """Checks the engine's API key with the engine (it must be running) and keeps the key only when the engine accepts it."""
        engine = self.current_code().partition(":")[2]
        key = str(self.engine_key_field.stringValue()).strip()
        if not key:
            self.engine_key_status.setStringValue_("Paste the API key first.")
            return
        self.engine_key_status.setStringValue_("Checking…")

        def work():
            running, count = local_model.engine_with_key(engine, key)
            AppHelper.callAfter(self.engine_key_checked, engine, key, running, count)

        threading.Thread(target=work, daemon=True).start()

    @objc.python_method
    def engine_key_checked(self, engine, key, running, count):
        if self.current_code() != f"local:{engine}":   # the person picked another engine meanwhile
            return
        name = local_model.ENGINES[engine].name
        if not running:
            self.engine_key_status.setStringValue_(f"{name} is not running. Start it, load a model, then save the key again.")
        elif count is None:
            self.engine_key_status.setStringValue_(f"{name} did not accept that key. Copy it again from {name}'s settings.")
        else:
            try:
                set_key(engine, key)
            except Exception as error:   # shown in the window, not raised
                self.engine_key_status.setStringValue_(f"Could not keep the key in the Keychain: {error}")
                return
            self.engine_key_field.setStringValue_("")
            self.engine_key_status.setStringValue_(f"✓ {name}'s key works. {count} model{'' if count == 1 else 's'} listed below.")
            model = self.selected_model()
            self.refresh_models(model.id if model else "")

    @objc.python_method
    def show_engine(self, engine: str, preferred):
        """The entry for one engine on this Mac: its models in the popup, whether it is running, the row that opens its page, and its key row."""
        info = local_model.ENGINES[engine]
        self.engine_key_title.setStringValue_(f"{info.name}'s API key (only if it asks for one)")
        self.engine_note.setStringValue_("" if engine == "llama" else "Checking…")
        self.get_engine_button.setHidden_(True)
        for view in (self.engine_key_title, self.engine_key_field, self.save_engine_key_button, self.engine_key_status):
            view.setHidden_(True)
        self.refresh_models(preferred)

        def work():
            AppHelper.callAfter(self.engine_checked, engine, local_model.engine_state(engine))

        threading.Thread(target=work, daemon=True).start()

    @objc.python_method
    def engine_checked(self, engine, state):
        if self.current_code() != f"local:{engine}":   # the person picked another entry meanwhile
            return
        info = local_model.ENGINES[engine]
        if engine == "llama":
            text, page = "Runs entirely on this Mac: nothing leaves it. Local models are slower and less accurate than Gemini.", False
        elif state == "on":
            text, page = f"{info.name} is running. Its models are listed above.", False
        elif state == "key":
            text, page = f"{info.name} is running and asks for an API key. Paste it below.", False
        else:
            text, page = f"{info.name} is not running. Start it, load a model in it, then choose it here.", bool(info.page)
        self.engine_note.setStringValue_(text)
        self.get_engine_button.setTitle_(f"Get {info.name}")
        self.get_engine_button.setHidden_(not page)
        self.engine_key_status.setStringValue_("Key saved in your Mac's Keychain." if info.keyed and get_key(engine) else "")
        for view in (self.engine_key_title, self.engine_key_field, self.save_engine_key_button, self.engine_key_status):
            view.setHidden_(not info.keyed)

    def getEngine_(self, sender):
        """Opens the engine's own download page (the entry's button, shown when it is not running and the page is known)."""
        page = local_model.ENGINES[self.current_code().partition(":")[2]].page
        if page:
            NSWorkspace.sharedWorkspace().openURL_(NSURL.URLWithString_(page))

    @objc.python_method
    def other_checked(self, code, key, models, problem):
        if code != self.current_code():   # the person picked another provider meanwhile
            return
        if problem:
            self.other_status.setStringValue_(problem)
            return
        try:
            if key:
                set_key(code, key)
        except Exception as error:   # shown in the window, not raised
            self.other_status.setStringValue_(f"Could not keep the key in the Keychain: {error}")
            return
        self.other_key_field.setStringValue_("")
        self.model_combo.removeAllItems()
        self.model_combo.addItemsWithObjectValues_(models)
        if key:
            self.other_status.setStringValue_("✓ Your key works. It's kept in your Mac's Keychain." + (" Pick a model below." if models else ""))
        else:
            self.other_status.setStringValue_(f"Connected. {len(models)} models listed. Pick one below." if models else "Connected.")

    @objc.python_method
    def place_chatgpt(self):
        """The ChatGPT rows, from the top down: the buttons that fit the state, and the models once the plan can be used."""
        ready, known = self.chatgpt_state == "ready", self.chatgpt_state in ("ready", "no_plan")
        s = Stack(self.model_view)
        s.top = self.other_top
        s.add(self.chatgpt_title, 16, gap=4)
        s.add(self.chatgpt_status, text_height(self.chatgpt_status, FULL_W))   # as tall as what it says now
        waiting = self.chatgpt_waiting
        self.chatgpt_in_button.setHidden_(not waiting and (ready or self.chatgpt_state == ""))
        self.chatgpt_out_button.setHidden_(waiting or not known)
        self.chatgpt_usage_button.setHidden_(not known)
        s.buttons(*[b for b in (self.chatgpt_in_button, self.chatgpt_out_button, self.chatgpt_usage_button) if not b.isHidden()])
        self.chatgpt_model_title.setHidden_(not ready)
        self.chatgpt_popup.setHidden_(not ready)
        if ready:
            s.add(self.chatgpt_model_title, 16, gap=4)
            s.add(self.chatgpt_popup, CONTROL_H)
        s.add(self.chatgpt_note, self.chatgpt_note_h)

    @objc.python_method
    def show_chatgpt(self, state: str, line: str = ""):
        """The ChatGPT rows for a state ("out", "ready", "no_plan", or "" while it is being read)."""
        self.chatgpt_state = state
        self.chatgpt_in_button.setTitle_("Cancel" if self.chatgpt_waiting else SIGN_IN)
        self.chatgpt_status.setStringValue_("Waiting for you in the browser…" if self.chatgpt_waiting else line or chatgpt_auth.STATUS_LINES.get(state, "Checking…"))
        self.place_chatgpt()

    @objc.python_method
    def refresh_chatgpt(self, preferred=None, line=""):
        def work():
            state = chatgpt_auth.status()
            models, problem = ([], "")
            if state == "ready":
                try:
                    models = chatgpt_auth.models()
                except Exception as error:   # shown in the window, not raised
                    problem = provider_refusal(error, "chatgpt") or "I couldn't list your ChatGPT models. Try again in a moment."
            AppHelper.callAfter(self.chatgpt_checked, state, models, problem or line, preferred)

        threading.Thread(target=work, daemon=True).start()

    @objc.python_method
    def chatgpt_checked(self, state, models, problem, preferred):
        if self.current_code() != "chatgpt":   # the person picked another provider meanwhile
            return
        index = self.chatgpt_popup.indexOfSelectedItem()
        current = self.chatgpt_slugs[index] if 0 <= index < len(self.chatgpt_slugs) else ""
        self.chatgpt_slugs = [slug for slug, _ in models]
        self.chatgpt_popup.removeAllItems()
        self.chatgpt_popup.addItemsWithTitles_([name for _, name in models])
        wanted = next((slug for slug in (preferred, current, load_settings()["model_id"]) if slug in self.chatgpt_slugs), None)
        if models:
            self.chatgpt_popup.selectItemAtIndex_(self.chatgpt_slugs.index(wanted) if wanted else 0)
        self.show_chatgpt(state, problem)

    def chatgptSignIn_(self, sender):
        if self.chatgpt_waiting:   # the button reads Cancel
            self.chatgpt_cancel.set()
            return
        self.chatgpt_waiting = True
        self.chatgpt_cancel = threading.Event()
        self.show_chatgpt(self.chatgpt_state)
        cancel = self.chatgpt_cancel

        def work():
            try:
                chatgpt_auth.sign_in(cancel)
                problem = ""
            except UserError as error:   # shown in the window, not raised
                problem = str(error)
            except Exception:
                problem = "I couldn't finish signing in with ChatGPT. Try again in a moment."
            AppHelper.callAfter(self.chatgpt_signed_in, problem)

        threading.Thread(target=work, daemon=True).start()

    @objc.python_method
    def chatgpt_signed_in(self, problem):
        self.chatgpt_waiting = False
        self.show_chatgpt(self.chatgpt_state, problem)   # says why it did not work, or nothing
        self.refresh_chatgpt(None, problem)

    def chatgptSignOut_(self, sender):
        self.chatgpt_status.setStringValue_("Signing out…")

        def work():
            AppHelper.callAfter(self.chatgpt_signed_out, chatgpt_auth.sign_out())

        threading.Thread(target=work, daemon=True).start()

    @objc.python_method
    def chatgpt_signed_out(self, revoked):
        self.chatgpt_slugs = []
        self.chatgpt_popup.removeAllItems()
        self.show_chatgpt("out", SIGNED_OUT + ("" if revoked else " I couldn't reach ChatGPT to end it from here, so do disconnect it there."))

    def chatgptUsage_(self, sender):
        NSWorkspace.sharedWorkspace().openURL_(NSURL.URLWithString_(chatgpt_auth.USAGE_PAGE))

    def getOtherKey_(self, sender):
        NSWorkspace.sharedWorkspace().openURL_(NSURL.URLWithString_(KEY_PAGES[self.current_code()]))

    @objc.python_method
    def refresh_models(self, preferred):
        # Asked again every time this is shown, so a model pulled in another app is listed without a restart (the apps answer in the background).
        engine = self.current_code().partition(":")[2]

        def work():
            models = local_model.CATALOG if engine == "llama" else local_model.models_of(engine)
            AppHelper.callAfter(self.fill_models, engine, models, preferred)

        threading.Thread(target=work, daemon=True).start()

    @objc.python_method
    def fill_models(self, engine, models, preferred):
        # Every model is listed; the ones this Mac is short of memory for say so, and the choice is still the user's.
        # The choice stays on what was picked (or saved) when that is still listed.
        if self.current_code() != f"local:{engine}":   # the person picked another engine meanwhile
            return
        ids = [m.id for m in models]
        current = self.selected_model().id if self.models and self.model_popup.numberOfItems() else ""
        self.models = models
        self.model_popup.removeAllItems()
        self.model_popup.addItemsWithTitles_([local_model.label(m) for m in models])
        chosen = next((i for i in (preferred, current) if i in ids), ids[0] if ids else None)
        if chosen is not None:
            self.model_popup.selectItemAtIndex_(ids.index(chosen))
        self.show_model_status()

    @objc.python_method
    def selected_model(self) -> local_model.Model | None:
        index = self.model_popup.indexOfSelectedItem()
        return self.models[index] if self.models and 0 <= index < len(self.models) else None

    def modelChosen_(self, sender):
        self.show_model_status()

    @objc.python_method
    def show_model_status(self):
        """What the chosen model needs from this Mac, and the Download button for it (idle: not downloaded, or Cancel)."""
        model = self.selected_model()
        if self.downloading:
            return   # the progress line is showing
        if model is None:   # the engine lists no model: its line says so
            self.model_status.setStringValue_("")
            self.refresh_button.setHidden_(True)
            return
        _, fits = local_model.fit(model)
        have = local_model.downloaded(model)
        warn = "" if have or local_model.enough_disk(model) else f"Not enough free disk space ({local_model.free_disk_gb():.0f} GB free)."
        note = local_model.have_text(model) if have else warn
        # An engine's model has no size or memory here, unless it is a file Cornet can see (Ollama's): the engine has them.
        self.model_status.setStringValue_("\n".join(p for p in (fits if model.engine in ("llama", "ollama") else "", note) if p))
        self.refresh_button.setTitle_("Download")
        self.refresh_button.setHidden_(have or model.engine != "llama")

    def downloadPressed_(self, sender):
        if self.downloading:   # the button reads Cancel
            local_model.SERVER.stop()
            return
        model = self.selected_model()
        if model is None or not local_model.enough_disk(model):
            return
        self.downloading = True
        self.refresh_button.setTitle_("Cancel")
        self.model_status.setStringValue_("Starting the download…")

        def progress(fraction, phase):
            text = (f"Downloading {model.name}: {fraction * 100:.0f}%" if phase == "downloading"
                    else f"Loading {model.name} into memory…")
            AppHelper.callAfter(self.model_status.setStringValue_, text)

        def work():
            try:
                local_model.SERVER.start(model, progress)
                error = ""
            except Exception as e:   # shown in the window, not raised
                error = "" if str(e) == "cancelled" else str(e)
            AppHelper.callAfter(self.download_done, error)

        threading.Thread(target=work, daemon=True).start()

    @objc.python_method
    def download_done(self, error):
        self.downloading = False
        self.show_model_status()
        if error:
            self.model_status.setStringValue_(error)

    @objc.python_method
    def model_panel(self) -> NSView:
        # One choice: a model on this Mac, Google Gemini, or another provider with the person's own key. Each has its rows, in the same place;
        # the other's are hidden.
        view = self.panel()
        self.model_view = view
        s = Stack(view)
        self.models: list[local_model.Model] = []   # what the picker lists for the chosen engine (filled by refresh_models)
        self.downloading = False
        self.provider_popup = popup([name for name, _ in PROVIDERS], self, "providerPicked:")
        s.section("How Cornet thinks")
        s.add(self.provider_popup, CONTROL_H)
        start = s.top
        self.model_title = s.add(caption("Model", 0, 0, FULL_W), 16, gap=4)
        self.model_popup = popup([], self, "modelChosen:")
        self.refresh_button = push_button("Download", self, "downloadPressed:")   # Cornet's own engine only
        s.with_button(self.model_popup, self.refresh_button)
        self.model_status = s.text("", size=11, room="X\nX\nX")  # room for a full error
        self.engine_note = s.text("", size=11, room="X\nX\nX")   # whether the engine is running, and how to start it
        self.get_engine_button = push_button("Get it", self, "getEngine:")
        s.buttons(self.get_engine_button)
        # An engine that asks for an API key has its key here (Strata's, LM Studio's...). Its key is kept in the Keychain under the engine's name.
        self.engine_key_title = s.add(caption("API key (only if it asks for one)", 0, 0, FULL_W), 16, gap=4)
        self.engine_key_field = secure_field("Paste the API key")
        self.save_engine_key_button = push_button("Save key", self, "saveEngineKey:")
        s.with_button(self.engine_key_field, self.save_engine_key_button)
        self.engine_key_status = s.text("", size=11, room="X\nX")
        local_end, s.top = s.top, start
        self.key_title = s.add(caption("Your Gemini key", 0, 0, FULL_W), 16, gap=4)
        self.key_field = secure_field("Paste your key")
        self.save_key_button = push_button("Save key", self, "saveKey:")
        s.with_button(self.key_field, self.save_key_button)
        self.get_key_button = push_button("Get a free key…", self, "getKey:")
        s.buttons(self.get_key_button)
        self.key_status = s.text("", size=11, room="Key saved in your Mac's Keychain")
        self.gemini_model_popup = popup([name for name, _ in GEMINI_MODELS])
        s.add(self.gemini_model_popup, 26, w=FULL_W)
        self.gemini_note = s.text("Your screenshots and what you ask go to Google to be answered. Google sets the limits and any charges.")
        gemini_end, s.top = s.top, start
        # The other providers: a server address (custom only), the key, the models and a note. Placed by place_other(), which moves them when the address is not shown.
        self.base_title = caption("Server address", 0, 0, FULL_W)
        self.base_field = text_field("http://localhost:1234/v1")
        self.other_key_title = caption("Your key", 0, 0, FULL_W)
        self.other_key_field = secure_field("Paste your key")
        self.other_save_button = push_button("Save key", self, "saveOtherKey:")
        self.other_get_button = push_button("Get a key…", self, "getOtherKey:")
        self.other_status = label("", 0, 0, FULL_W, 20, size=11, quiet=True)
        self.other_model_title = caption("Model", 0, 0, FULL_W)
        self.model_combo = NSComboBox.alloc().initWithFrame_(NSMakeRect(0, 0, FULL_W, CONTROL_H))   # a list, and a name typed in when the list lacks it
        self.model_combo.setCompletes_(True)
        self.model_combo.setNumberOfVisibleItems_(14)
        self.other_note = label("", 0, 0, FULL_W, 20, size=11, quiet=True)
        self.other_status_h = text_height(self.other_status, FULL_W, "X\nX")
        self.other_note_h = text_height(self.other_note, FULL_W, "X\nX\nX\nX")
        self.other_top = start
        # ChatGPT plan: no key, a sign-in in the browser. Placed by place_chatgpt(), which moves them with the state.
        self.chatgpt_state, self.chatgpt_waiting, self.chatgpt_slugs, self.chatgpt_cancel = "", False, [], threading.Event()
        self.chatgpt_title = caption("Your ChatGPT account", 0, 0, FULL_W)
        self.chatgpt_status = label("", 0, 0, FULL_W, 20, size=11, quiet=True)
        self.chatgpt_in_button = push_button(SIGN_IN, self, "chatgptSignIn:")
        self.chatgpt_out_button = push_button("Sign out", self, "chatgptSignOut:")
        self.chatgpt_usage_button = push_button("Manage usage…", self, "chatgptUsage:")
        self.chatgpt_model_title = caption("Model", 0, 0, FULL_W)
        self.chatgpt_popup = popup()
        self.chatgpt_note = label(CHATGPT_NOTE, 0, 0, FULL_W, 20, size=11, quiet=True)
        self.chatgpt_note_h = text_height(self.chatgpt_note, FULL_W)
        s.top = max(gemini_end, local_end, start)
        return view
