# Privacy

Cornet looks at your screen and acts on it for you. This page says what leaves your Mac and where it goes. It is written from how the software works; keep it in step with the code. The authors run no servers, have no accounts, and receive nothing from your copy of Cornet.

## What stays on your Mac
- **Your voice.** What you say is turned into text on your Mac (Whisper, Parakeet or Moonshine). No audio leaves it.
- **Spoken answers.** macOS's own voices, or Kokoro, read the answer on your Mac.
- **Memory and recent conversations.** Short notes and the words of recent conversations are plain files on your Mac. Only the notes that match a request are put in the prompt sent to the model you chose. Passwords, keys and card numbers are never saved.
- **Settings and logs.** They are in `~/Library/Application Support/Cornet`. The logs hold error text and file paths, not what was on your screen.
- **Your keys and sign-in.** The key of each provider you use (Gemini, Anthropic, OpenAI, OpenRouter, or a server of your own), your TypeSafe key if you add one, and the tokens of your ChatGPT sign-in if you use your ChatGPT plan, are in the macOS Keychain. Nothing of them is in the settings file or the logs.
- There is no analytics and no automatic crash reporting. "Send diagnostics" only builds a file you can read and choose to send yourself.

## What leaves your Mac
| What | What is sent | To whom |
| --- | --- | --- |
| **A model on this Mac** (a choice on first launch and in Settings > Model) | Nothing | Nobody |
| **Google Gemini with your own key** | Screenshots of the screen, your request text, and the model's tool calls and results | Google, under your own account and Google's terms. Free keys may let Google use what you send to improve its products; check Google's current terms |
| **Anthropic Claude with your own key** | Screenshots of the screen, your request text, and the model's tool calls and results | Anthropic, under your own account and Anthropic's terms |
| **OpenAI with your own key** | The same | OpenAI, under your own account and OpenAI's terms |
| **Your ChatGPT plan** (Settings > Model > ChatGPT plan, signed in with ChatGPT) | Screenshots of the screen, your request text, and the model's tool calls and results | OpenAI, under your ChatGPT account's terms and limits; what Cornet uses counts against your plan (ChatGPT > Settings > Usage). The sign-in shares your name, email and picture with Cornet, which keeps the tokens only in your Keychain. Cornet never sees your ChatGPT password and gets no access to your conversations. It is an OpenAI preview for open-source apps that OpenAI may change. Sign out in Settings > Model removes the tokens from your Mac; to end the connection fully, disconnect Cornet in ChatGPT under Settings > Security and login > Login connections |
| **OpenRouter with your own key** | The same | OpenRouter, and the company that runs the model you chose, under your own account and their terms |
| **Another OpenAI-compatible server** (LM Studio, vLLM, Groq...) | The same | The server at the address you gave. If the address is `localhost` or `127.0.0.1` it runs on your Mac and nothing leaves it (Cornet does not ask first); any other address receives your screenshots |
| **Making pictures** (needs a Gemini key) | The description of the picture, and a reference picture when Cornet uses one | Google, with your key |
| **Web access** (off by default) | Search words and page addresses the assistant looks up | Public search engines (through the ddgs search library), then the sites themselves |
| **Connectors** (Settings > Connectors, added by you) | What the task requires, sent to the address you gave; your access token goes only to that service | That service |
| **Decision checks** (only if you add your own TypeSafe key to the Keychain) | The text of your request in short pieces, the names of installed and running apps (excluded apps left out), the action's name and the control or code it would use, and for risk checks a screenshot shrunk to 1024 pixels wide. No screenshot is taken while an excluded app is showing | TypeSafe, a separate company with its own terms. Without a key, plain rules on your Mac decide and nothing is sent |
| **Model and engine downloads** | The file name you chose | Hugging Face and GitHub, when you download a local model or voice, or build the app |
| **Update checks** | Your version number | Only if you build Cornet with Sparkle and a feed address. Off by default |
| **Phone on your home network** (Settings > Remote) | Your phone's requests, screenshots, answers and approvals, directly | Your own network. The connection is not encrypted, so use it on a network you trust (or through Tailscale) |

Screenshots can contain private things. Cornet asks once for each provider before the first screenshot is sent. You can keep them from leaving by choosing a model on this Mac (or a server on this Mac), or by excluding the app (passwords on screen, messages) in Settings > Privacy. Cornet only captures the screen when you ask, and asks you to confirm risky actions before it clicks or types, unless you change that in Settings > Safety.

Developer tracing (Settings > Developer) writes what the model saw and did to files on your Mac, or to a viewer on your Mac (127.0.0.1). It is off by default and sends nothing out.

## Excluded apps (Settings > Privacy)
Apps you list there are never named to an AI service, are left out of the app list, and while one of their windows is showing Cornet takes no screenshot, reads no controls and does nothing. It does not cover what you type or say yourself (if you ask to open an excluded app, those words go to the model), nor the app's own data on your Mac.

## Safety
Cornet asks before things that are hard to undo, and after it has read a web page or document it asks before leaving by an address it was not given. **Settings > Safety > "How much Cornet asks"** has three levels: ask on every action; Auto (the default), which asks only when an action looks risky; and Bypass, which turns every question off and is labelled dangerous.

## No warranty
Cornet is free, open-source software (see `LICENSE`). It can make mistakes: check what matters.
