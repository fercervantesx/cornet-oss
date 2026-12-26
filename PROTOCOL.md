# Cornet Remote protocol

The contract between the Mac app (Cornet) and a phone client on the same network. `scripts/remote_cli.py` is a small
reference client.

## Transport

- One WebSocket connection per phone session. The Mac listens on port 8567 (`remote.PORT`).
- v1 is a direct connection: the phone reaches the Mac over the home LAN, or over any mesh
  network the user already runs (for example Tailscale on their own account). Plain `ws://` is
  acceptable because those transports are private networks.

## Pairing and authentication

- The Mac's Settings generates a token: 64 lowercase hex characters (32 random bytes).
- Pairing is by QR code. The QR payload is two lines: the full URL on the first and the token on
  the second (`<url>\n<token>`), so one scan connects the app. The app stores both.
- After connecting, the phone must be the first to speak, within 5 seconds: one `hello` frame.
- A wrong or late hello closes the connection (close codes below).
- `confirm` and `interrupt` act at once, even while a turn is running (the turn may be waiting for
  exactly that answer); every other command is handled in order, after the running turn.
- A `request` that arrives while the person's own turn is running **steers** it (a running job is not that turn: stop it with `job_stop`, steer it with `job_steer`): the turn stops at once, as with `interrupt`, and the request runs next. The agent is told it was interrupted and that the message redirects it.
- One phone at a time. A second successful hello immediately closes the older connection with
  code 4500, so re-opening the app always wins.

## Frames

- JSON text frames for every control message.
- Binary frames: phone to Mac they are voice recordings (WAV: PCM16, mono, any sample rate —
  macOS resamples for Whisper) or, between `listen_start` and `listen_end`, raw PCM16 mono chunks of a
  streamed request (no header); Mac to phone they are JPEG screenshots or WAV speech (PCM16,
  mono, the rate the voice produces). The phone tells them apart by their first bytes (`RIFF`
  is audio). Any other binary frame is a protocol error.
- A `screenshot` message is two frames in a row: its JSON frame first, the JPEG binary right
  after it. A `speech` message is the same: its JSON frame, then the WAV binary.

## Client to Mac

| type | fields | meaning |
| --- | --- | --- |
| `hello` | `token: string` | first message, always, within 5 s of connecting |
| `request` | `source: "text"`, `text: string` (1..2000 chars) | start a turn with a typed request |
| `request` | `source: "voice"` | start a turn with the voice recording sent just before on the same connection (one binary WAV frame, at most 20 MB) |
| `confirm` | `yes: boolean` | answer to a pending `confirm_request`: approve or decline the described action. The Mac acknowledges at once with a `status` (`acting` for a yes, `declined: nothing was done` for a no) or an `error` (timed out); the app shows the tap immediately and clears the card on that event |
| `interrupt` | — | stop speech, the pending confirmation, and the action sequence like Esc does on the Mac |
| `listen_start` | `rate?: 8000..48000` (default 16000) | start streaming a request: until `listen_end`, binary frames are raw PCM16 little-endian mono chunks at that sample rate (at most 256 KB each). The Mac finds where the speaker stops and answers as for a voice request |
| `listen_end` | — | stop streaming. Chunks still in flight afterwards are ignored, so always send this when the phone stops |
| `answer` | `id: string`, `yes: boolean` | answer a `notice`: `yes` approves (or dismisses, when the notice asks nothing), `no` denies. Acted on at once, even during a turn, like `confirm`. An *approval* of a coding session's permission is not accepted over the plain LAN connection (it is not encrypted); a phone there may deny or dismiss, not approve |
| `new_session` | — | forget the conversation so far: the Mac clears the agent's memory and the transcript it would replay on reconnect, and stops any turn or call in progress. The phone empties its own chat |
| `job_stop` | — | stop the running jobs (workflows and projects), not the person's own request. Acted on at once |
| `job_steer` | `text` | tell the running project something: it follows it from now on, and the running step is told now. The Mac answers with a `transcript` line |
| `take_over` | — | the person will carry on by hand: Cornet stops where it is (like `interrupt`) and the Mac answers with a `page` event holding the address of the page its browser was on, for the phone to open in its own browser. Acted on at once, even during a turn |
| `call_start` | `language?: "es"/"en"` (default `es`), `greeting?: string` (up to 200 characters) | open a call: the Mac greets in that language, with the greeting if one is given and otherwise one the model writes, then every voice request is answered by voice (see Calls) |
| `call_end` | — | hang up; also implied when the phone's connection closes |

## Mac to client

| type | fields | meaning |
| --- | --- | --- |
| `welcome` (reconnect) | `protocol: 1`, `transcript: [{turn, role, text}...]`, `confirm_request?`, `notices?: [{id, text, ask}]`, `status?` | sent right after a valid `hello`; replays the recent transcript, the confirm card if an action is still waiting for approval, and the notices still open. Screenshots and previews are not replayed. |
| `status` (job) | `text: "working: <goal>"` … `"working-end"` | a workflow or project is running on its own: show its goal and a Stop button (send `job_stop`) until `working-end`. Not a chat line |
| `status` | `turn`, `text` | one of `thinking`, `acting`, `speaking`, `ready`, or a Mac-side error summary |
| `transcript` | `turn`, `role: "user"/"cornet"`, `text` | durable conversation line; added when a request is accepted and when the answer is complete |
| `caption` | `turn`, `text` | streaming text as it is produced (`You: …` on the way in, answer pages on the way out) |
| `screenshot` | `turn`, `id`, then binary JPEG | one per agent round and per `look`; `id` starts at 1 and only grows |
| `preview` | `turn`, then binary JPEG | a live frame of Cornet's own browser while it works, at most about one a second; shown as a small picture that opens larger. Not replayed on reconnect and not part of the conversation |
| `page` | `turn`, `url: string` | in answer to `take_over`: the web address (http or https) the browser was on; the phone opens it in its own browser. An `error` follows instead when no page is open |
| `ui` | `turn`, `spec` | a structured answer (a comparison, a few figures) to draw in the chat: a json-render spec `{root, elements: {id: {type, props, children}}}` limited to the catalog `Card, Stack, Heading, Text, Metric, Table, Badge, Link`. Data, never code; the only thing that can be tapped is a `Link` (https). The Mac checks it before sending (`cornet/remote/ui_spec.py`) and the phone ignores anything outside the catalog |
| `confirm_request` | `turn`, `text` | an action is waiting; until `confirm` arrives nothing is done |
| `notice` | `turn`, `id`, `text`, `ask: boolean` | a coding session the user armed (Claude Code, through Cornet) has news and the Mac card went unanswered for the configured time. `ask: true` waits for an `answer` (Approve / Deny); otherwise it is a message to dismiss. Independent of the conversation's turns |
| `notice_end` | `turn`, `id` | that notice was answered or dismissed (on the Mac or another phone); remove it |
| `heard` | `turn` | the Mac decided the streamed request is complete and started its turn; the phone stops sending chunks (and sends `listen_end`) |
| `speech` | `turn`, `text`, then binary WAV | one spoken sentence of a call, for the phone to play in order; sent only while a call is open |
| `progress` | `turn`, `title`, `steps: [{title, status: pending/running/done/skipped}]`, `feed: string[]` | what a running job (a workflow or project) is doing: its plan and the last dozen things it did, newest last. Sent when a step changes and when it does something; the phone shows it behind the job banner. Cleared by `working-end` |
| `reaction` | `turn`, `emoji` | an emoji on the person's latest `transcript` line (one per message; a later one replaces it). Not replayed on reconnect |
| `suggestions` | `turn`, `options: string[]` | Cornet is stuck after several failed checks and has asked a question (a `transcript` line); these are answers to offer as buttons. Tapping one is sent as a text `request`. Clear them when any request is sent |
| `turn_done` | `turn` | the turn ended (with or without success) |
| `error` | `turn`, `text` | short user-facing failure description. It never carries a purchase or upgrade call to action: the phone app does not sell or link to a purchase |

Every event the Mac sends carries the `turn` it belongs to (`0` before the first request).

## Calls

A call is hands-free voice on the phone's microphone and speaker. The Mac keeps doing all the work.

1. The phone sends `call_start`. The Mac takes a turn for it, speaks a greeting in the call's
   language as a `transcript` line plus a `speech` event, and ends the turn with `turn_done`.
2. The phone sends `listen_start` and streams the microphone as raw PCM chunks. The phone never
   judges speech: the Mac runs a voice-activity detector (Silero) on the stream, and when the
   speaker has finished (speech, then the pause set in Settings, 1.5 s by default) it sends `heard`.
   The phone then stops streaming with `listen_end`. (Hold-to-talk still works: one WAV frame, then
   a `request` with `source: "voice"`.)
3. The Mac transcribes the utterance in the call's language, runs the agent, and answers with `transcript`
   lines and a `speech` event per spoken sentence (the Mac's own speakers stay silent), then `turn_done`.
4. The phone plays the `speech` audio in order, and starts streaming again (`listen_start`) when the
   turn is done and the audio has finished. It sends no audio while it plays.
5. During a call the agent is told to ask whether it can help with anything else once it finishes
   a task.
6. `call_end`, or a closed connection, ends the call; later requests are answered as text again.

Everything the call says is also in the `transcript`, so the chat shows the whole conversation.

## Turn numbering

The Mac assigns `turn` (1, 2, ...) each time it accepts a `request`. The phone never proposes
turn numbers.

## Close codes

| code | meaning |
| --- | --- |
| 4001 | hello did not arrive within 5 s |
| 4002 | the first message was not a valid `hello`, or a frame broke the framing rules |
| 4003 | the token did not match |
| 4500 | a second phone connected and took over |

## Example: a voice turn with one confirmed action

Phone connects, sends hello, and gets nothing back until it asks for work (the Mac speaks only
when it has something to show):

```
> {"type": "hello", "token": "0c1a…9d"}
< {"type": "status", "turn": 0, "text": "thinking"}
> <binary WAV>
> {"type": "request", "source": "voice"}
< {"type": "caption", "turn": 1, "text": "You: save and quit everything"}
< {"type": "transcript", "turn": 1, "role": "user", "text": "save and quit everything"}
< {"type": "screenshot", "turn": 1, "id": 1}
< <binary JPEG>
< {"type": "confirm_request", "turn": 1, "text": "I am about to type 'cmd+s'. Say yes to continue."}
> {"type": "confirm", "yes": true}
< {"type": "screenshot", "turn": 1, "id": 2}
< <binary JPEG>
< {"type": "transcript", "turn": 1, "role": "cornet", "text": "Saved, and quitting now."}
< {"type": "turn_done", "turn": 1}
< {"type": "status", "turn": 1, "text": "ready"}
```
