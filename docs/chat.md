# Chat integration

Control mifal from a chat: pick the repo to work on, see task status, create a task, retry a failed one. One bot
serves every repo. Telegram is the only service today; the core logic sits behind a small interface so another can be
added without touching it.

## Setup (Telegram)

1. Talk to [@BotFather](https://t.me/BotFather), send `/newbot` and copy the token it gives you.
2. Find your numeric Telegram ID (message [@userinfobot](https://t.me/userinfobot), or message your bot while it is
   enabled: an unauthorised user is told their ID).
3. Put both in the environment of `mifal serve`, or in `<MIFAL_HOME>/.env` (default `~/.mifal/.env`):

   ```
   MIFAL_TELEGRAM_BOT_TOKEN=123456:abc...
   MIFAL_TELEGRAM_ALLOWED_IDS=111111111,222222222
   ```

   The process environment wins over the file. The file is re-read on every settings save and on **Reload & test**
   (Settings → Chat), so no restart is needed.
4. Settings → Chat → turn on **Telegram bot**, then Save. The badge shows `Connected` once it polls.

The token is a secret, so it is never stored in the settings database or returned by the API. Only the on/off flag
(`chat.telegram_enabled` in the global settings) lives in the UI. `GET /api/chat/status` returns the state, whether a
token is set and how many IDs are allowed, never their values.

**Authorisation.** Only IDs in `MIFAL_TELEGRAM_ALLOWED_IDS` are served (matched on the message sender, also in group
chats). An empty list denies everyone. Anyone else gets one reply, `Not authorized (your Telegram ID: N)`, nothing is
run, and the attempt is logged.

## Troubleshooting

**Reload & test** (Settings → Chat, `POST /api/chat/reload`) re-reads the env file, restarts the bot without touching
any other setting, calls Telegram's `getMe` and shows the bot's `@username`, so you can check you are messaging the
right bot (the bot also checks itself this way whenever it starts, so the name shows without a click). The badge
shows **Error**, with Telegram's description, when the last poll failed or the bot is waiting out a rate limit, and
goes back to `Connected` on the next good poll.

- **`HTTP 429, retry after Ns`**: Telegram is rate-limiting the token. mifal waits at least that long before polling
  again, also across settings saves and reloads, so retrying does not make it worse. Wait it out, or send `/revoke`
  to [@BotFather](https://t.me/BotFather), put the new token in `.env` and click **Reload & test**.
- **`HTTP 401`**: the token is wrong or revoked. Fix `.env` and reload.
- **Connected but the bot stays silent**: check the bot username matches the bot you message, that your ID is in
  `MIFAL_TELEGRAM_ALLOWED_IDS`, and that no other client polls the same token. Each received update logs one
  `telegram update from sender <id>` line (never the text) in `~/.mifal/logs/server.log`.

## Buttons

Send `/start` (or `/menu`) to get a main menu of buttons: Repos, Workflows, Status, New task, Merge (only when the
merge manager is on) and Help. Each button shows only that context's buttons: one button per active workflow, then one
per running or failed task, then Retry / From scratch / Mark reviewed / Merge. From scratch and Merge ask for
confirmation first. Every screen has a ⬅️ Exit button back to the main menu, and tapping a button edits the message in
place. New task asks for the title as your next message. Unknown text and `/help` show the menu or the help with an
Exit button. Slash commands still work. Button taps are authorised like messages.

### Skills (Telegram)

With the toggle `mifal-140-telegram-skills` on (Toggles page; needs `mifal-139-skill-buttons`) the menu has a
🧩 Skills button. It lists the skills active for the selected repo and the `telegram` chat type, then asks what to work
on (the repo or a task) and opens a session: one per user, 24 hours idle expiry. While a session is open, plain text
messages are turns of the skill (read-only on the repo, the server re-checks the skill on each turn); outside a session
free text still just shows the menu. Callbacks: `z` (skills), `z:<i>` (what to work on), `z:<i>:<n>` (start; `0` is the
repo, `n` a task), `zq:<q>:<o>` (a question's option), `zt` / `zy` / `zn` (Create ticket, confirm, cancel), `ze` (End).
See [skills.md](skills.md#telegram).

## Commands

| Command | What it does |
|---|---|
| `/repos` | list the registered repos, marking the one you chose |
| `/repo <id>` | choose the repo to work on (kept per user across restarts; a single repo is chosen for you) |
| `/status` | per active workflow: tasks per column, plus the failed and running ones |
| `/status <n>` | the latest run of issue `n`: status, current step, error, PR |
| `/new <title>` | create an issue and start it in the first active workflow; extra lines become the description |
| `/idea <text>` | save an idea (source Telegram); `/idea` alone, or the 💡 Idea button, saves your next text, voice message or photo (a voice message or photo alone is always saved) |
| `/retry <n> [scratch]` | retry a failed or cancelled task; resumes by default, `scratch` starts over |
| `/start`, `/menu` | the main menu of buttons |
| `/help` | usage |

## Notifications

The bot speaks first when something waits for you. Every time the hub rebuilds the [attention list](attention.md)
(`Hub.refresh_attention`, the one definition of "an item appeared / left"), `chat/notify.py` compares it with what it
already sent. A new item of one of five kinds is pushed to every allowed chat, with buttons that call the same runtime
code as the app's buttons:

| Kind | The message | Buttons |
|---|---|---|
| question | the questions (cut to fit; a question with the shape of #1474 is shown whole: it drops Where we are, Why it matters, the change line and What, in this order, and never an answer, to stay within 3,000 characters; then whole questions, "N more questions: open the run in mifal", and no "Accept all recommended") | **Answer** |
| environment | the diagnosis | **Retry** (an empty answer, as in the app), **Answer** |
| run_failed | the step that failed and the reason | **Retry** (resume) |
| merge_failed | the one-line summary | **Retry merge** |
| needs_review | the PR's title, its risk level and number | **Mark reviewed**, **Open PR** (a GitHub link) |
| web_access | the host and exact URL, the role and step, and "The agent says: “…”" (the agent's own words in quotes, never an instruction) | **Allow for this run**, **Always allow**, **Always *.suffix** (one host with a subdomain), **Deny**; each answers every host still open |

- **Once per item.** One message per item `id` and chat. The ids sent are stored in the home database (`settings` key
  `chat_attention`), so a restart sends nothing twice; an item that appeared while the server was down is sent at the
  next start. The first start with this feature records what already waits and sends nothing. A failed send is retried
  on the next pass (3 tries), for that chat only.
- **Answering.** **Answer** makes your next message the answer. With one question it is that question's answer; with
  several (and for an environment problem) it is saved as the note. The bot shows what will be sent and asks you to
  confirm (**Send** / **Cancel**). Any other button or command, or Exit, cancels. Answers are at most 8000 characters.
  It is the app's `answer_review` call, so the run resumes and the run page shows the answer.
- **Handled elsewhere.** When an item has left the list for two passes in a row (a briefly unreadable source is not
  "handled"), its message is edited to "Handled: this no longer waits for you." and loses its buttons. Pressing an old
  button answers "Nothing to do: this was already handled". A refusal (merge manager off, run not waiting...) is
  reported in plain words. A tap on a question with an answer round always gets a reply (#1570): a refused write says "Not done: ...",
  any other failure "Not sent: ...". When the round was saved as sent but the run did not get it, the reply has one button,
  **Send again** (`i:<id>:qk`); the item's own buttons stay otherwise. With another mifal process running the repo, the write goes
  through that process (a control request) and is waited for up to 5 s.
- **Claude usage limit (#398).** When the account's limit pauses the runs, one message goes out ("mifal paused until
  19:20: Claude usage limit"), not one per run, and one more when the limit is over ("mifal resumed"). The message has
  no buttons; the attention item belongs to the account and disappears when the limit ends.
- **Switches.** Global Settings → Chat has one switch per kind (`chat.notify_question`, `notify_environment`,
  `notify_run_failed`, `notify_merge_failed`, `notify_needs_review`, `notify_usage_limit`; a web access request uses `notify_question`), all on by default; they matter when a chat
  service runs. An item of a kind that is off is not remembered, so it is pushed when you turn the kind on if it still
  waits.
- **Limits.** At most one message per item. When more than 5 new items are found within a minute they are sent as one
  summary message (no buttons) instead.
- **Who.** Only chats in the allow-list get a message, and only they can press a button. Prod verify messages are
  separate: a waiting deploy has one **Open the deploy list** button (`dl:<repo>`), which shows what goes live and one
  **Deploy all merged** button (`dm:<repo>:<digest>`); a list that changed since the message was sent is shown again and asked
  again, an unknown live version is never deployed from Telegram, and an old per-ticket button (`d:`) never deploys (docs/prod.md). Callbacks: `i:<item>:<a|r|m|v|wr|wa|ws|wd>` (Answer, Retry, Retry merge, Mark reviewed; web access: this run, always, always `*.suffix`, deny), `iy:<item>`
  (send the confirmed answer), `in:<item>` (cancel).

## The `ChatService` contract

All in `server/src/mifal/chat/`:

- `base.py`: `ChatService` (abstract), `IncomingMessage(service, chat_id, user_id, text, callback=None, message_id=None)`, `Button(label, data, url=None)` (`url`: a link button), `Reply(text, buttons, plain=False)` (`plain`: free text, no bold title line), `register_service`.
- `core.py`: `ChatController`, service-agnostic: authorisation, commands, repo selection, calls into the hub.
- `manager.py`: `ChatManager` reads the settings, builds and starts enabled services, and reloads on settings save.
- `telegram.py`: the Telegram implementation (long polling with stdlib `urllib`, no extra dependency).

```python
class ChatService(ABC):
    name: str                                  # unique key, e.g. "telegram"
    async def start(self, handler) -> None     # begin receiving; return quickly (run a background task)
    async def stop(self) -> None               # end it; safe to call twice
    async def send(self, chat_id: str, text: str) -> None
    async def send_reply(self, incoming, reply) -> None  # default: send(reply.text); Telegram renders an inline keyboard and edits the tapped message
    async def send_notification(self, chat_id, reply) -> str | None  # default: send_buttons, no id; Telegram returns the message id
    async def edit_notification(self, chat_id, message_id, text) -> None  # default: nothing; Telegram replaces the text and drops the buttons
    async def send_typing(self, chat_id: str) -> None  # default: nothing; Telegram sends the `typing` chat action
    # optional, with defaults: last_error, last_ok_at, identity, retry_after_s(), async check()
```

`handler` is `async (IncomingMessage) -> str | Reply | None`. The service calls it for each text message and button tap (Telegram polls `callback_query` updates and answers each tap) and sends back the
returned text (nothing for `None`). It must split replies the service cannot carry in one message, advance its own
receive cursor, survive network errors (back off and retry) and never log credentials.

## Adding a service

1. Implement `ChatService` in `chat/<name>.py`.
2. Register a factory in `chat/manager.py`: `register_service("<name>", factory)`. The factory gets the merged env
   mapping and returns the service, or `None` when it cannot run (for example no token).
3. Add `<name>_enabled: bool = False` to `ChatSettings` in `schemas/settings.py` (and the types in `web/src/lib/api/types.ts`).
4. Add its token and allow-list env var names to `_TOKEN_ENV` / `_ALLOWED_ENV` in `manager.py`, and a row in
   `web/src/features/settings/ChatSection.tsx`.

The controller identifies users as `(service, user_id)`, so nothing in `core.py` changes.


## Answer first in Telegram (issue #1473)

For a question with an answer round the first message has no pick, no star and no "Accept all recommended"; the questions are
asked one at a time (several questions: "Question 2 of 3" follows each first pick), each with a button per option in the stored
order and "Not sure, show me" (the pick comes back as a reply, with three optional reason
buttons). The first pick is stored, not sent: when a voice differs, a second message lists the picks and the one try to convince
with equal buttons Keep mine / Switch (Switch to mifal / to your assistant when both differ); when all agree the answer goes at
once. Callback data stays under 64 bytes. A typed answer (own words) to a single question is the first pick like a button
(and the final one on the second screen); with several questions a typed reply answers the next open question, and on the
second screen of several questions only the buttons are taken (Telegram points to mifal).
