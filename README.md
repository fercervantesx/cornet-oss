<p align="center"><img src="icon/Cornet-1024.png" width="160" alt="Cornet"></p>

<h1 align="center">Cornet</h1>

A free, open-source voice assistant for your Mac that sees your screen and acts on it. Hold a key, say what you want, and Cornet opens apps, clicks, types and reads for you. Python, PyObjC and [Strands Agents](https://strandsagents.com). macOS 13 or later, Apple Silicon.

**[Download Cornet for Mac](https://github.com/fercervantesx/cornet-oss/releases/latest)**: open the disk image and drag Cornet to Applications. It is signed and notarized by Apple.

There are no Cornet servers and no accounts. Cornet thinks with a model **on your Mac** (private and free, slower) or with **your ChatGPT plan** (sign in with ChatGPT, no key), or with a provider on **your own key**: Google Gemini (it has a free tier), Anthropic Claude, OpenAI, OpenRouter, or any server with an OpenAI-compatible API such as LM Studio, vLLM or Groq (faster and smarter; the provider receives your screenshots and requests). What leaves your Mac is listed in [docs/PRIVACY.md](docs/PRIVACY.md).

## Run it

    uv sync
    scripts/fetch_agent_desktop.sh && scripts/fetch_agent_browser.sh && scripts/fetch_llama.sh && scripts/fetch_three.sh   # engines the app carries, into vendor/ (gitignored)
    .venv/bin/python -m cornet                                                                                               # from source

On first launch Cornet asks, one step at a time, for the permissions it needs (microphone, accessibility, input monitoring, screen recording) and how it should think. For Gemini, make a free key at <https://aistudio.google.com/apikey> and paste it in; Cornet keeps it in your Keychain. For another provider choose "Use another AI provider…" (or later Settings > Model), pick Anthropic Claude, OpenAI, OpenRouter or "Another OpenAI-compatible server" (for LM Studio, `http://localhost:1234/v1`), paste the key and press Save key: Cornet checks it and lists the provider's models. Choose a model that accepts pictures, because Cornet looks at your screen with screenshots. (DeepSeek's own API takes no pictures, so it is not offered as a choice of its own. It can still be reached through OpenRouter or a custom server, with a model that accepts pictures.)

## Use your ChatGPT plan

With a paid ChatGPT plan (Go, Plus, Pro or Business) Cornet can think with the AI in your plan, with no API key. Choose "With your ChatGPT plan" on first launch, or Settings > Model > ChatGPT plan, press **Sign in with ChatGPT** and sign in in the browser. Cornet then lists the models your plan has; pick one and press Save.

- It is OpenAI's "Sign in with ChatGPT" for open-source and locally run apps ([developers.openai.com/siwc](https://developers.openai.com/siwc/token-sharing-open-source)). OpenAI offers it as a **preview** and may change or withdraw it; if that happens Cornet says so in a sentence and you can use another provider. A free ChatGPT account can sign in, but its plan can't be used by apps.
- What Cornet uses counts against your plan, like any other app that uses it. See and limit it in ChatGPT under **Settings > Usage** ("Manage usage…" in Settings > Model opens it). When the limit is reached Cornet says so instead of retrying.
- Cornet never sees your ChatGPT password and gets no access to your conversations. The sign-in shares your name, email and picture with Cornet; the tokens are kept only in your Mac's Keychain.
- **Sign out** in Settings > Model deletes the tokens from your Keychain and asks OpenAI to end the session. ChatGPT still lists the connection under Settings > Security and login > Login connections until you disconnect it there.
- Your screenshots and what you ask go to OpenAI, under your ChatGPT account's terms and limits (docs/PRIVACY.md).

## Build the app

    ./build.sh                                    # build/app/dist/Cornet.app; then Cornet.app/Contents/MacOS/Cornet --selftest

Signing and notarizing: see [docs/RELEASE_CHECKLIST.md](docs/RELEASE_CHECKLIST.md). Without `CORNET_SIGN_IDENTITY`, `build.sh` signs ad hoc and macOS forgets the permissions you grant after each rebuild. To keep them, make a free self-signed code-signing certificate in Keychain Access (Certificate Assistant > Create a Certificate > Code Signing) and set `CORNET_SIGN_IDENTITY` to its name.

## Develop

    .venv/bin/python -m pytest -q                 # the tests, ruff and the repository rules (tests/test_repo_rules.py)

Read [AGENTS.md](AGENTS.md) (or CLAUDE.md) first: it lists what the checks cannot decide. Tests run on a real Mac session, so patch anything that reads the screen, the window list or the mouse.

## Phone

The Mac can talk to a phone on your home network (Settings > Remote). The wire contract is [PROTOCOL.md](PROTOCOL.md). `scripts/remote_cli.py` is a small command-line client. For use away from home, put both on [Tailscale](https://tailscale.com). A phone app is not part of this repository.

## Contributing

Pull requests are welcome. Contributions are accepted under [CLA.md](CLA.md) and the project is licensed under the [AGPL-3.0](LICENSE). The name and icon are covered by [TRADEMARK.md](TRADEMARK.md).
