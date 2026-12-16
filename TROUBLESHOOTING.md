## Discord media downloads in Muse's fake-IP DNS environment

If the monitor rejects a Discord CDN attachment as non-public and you
have verified that your trusted runtime DNS maps official Discord hosts
to synthetic 198.18.0.0/15 addresses, explicitly enable compatibility
in the installation directory:

```sh
cd ~/muse-discord
touch .allow-discord-fake-ip
```

Requires curl. The exception applies only to exact cdn.discordapp.com
and media.discordapp.net HTTPS attachment URLs on port 443, whose DNS
answers are all in the synthetic range. TLS hostname/certificate
validation remains enabled, the checked addresses are passed to curl,
and redirects and urllib fallback are forbidden for synthetic addresses.
Other non-public addresses and other hosts remain rejected. This trusts
the operator's synthetic DNS/egress proxy; it is not equivalent to
verifying a real public origin IP. Disable with
`rm .allow-discord-fake-ip`. No restart is required for the marker itself,
but restart after updating monitor.py. Never enable this on an untrusted
network. File-size limits still apply.

## Privacy fork: intermittent mentions

This fork never polls guild history. A lost Gateway event during a
non-resumable disconnect cannot be recovered from channel history.
Check monitor.log for "Gateway received @mention <message_id>",
"Staged mention", "Queued mention", heartbeat reconnects and ingress
retries. A mention ledger entry with "no reply (worker's call)" means
the worker chose not to respond; "settings:" or "quarantined" means
an existing permission/safety gate declined the message. Check
/settings → Why no reply? for the same information.

## Intermittent REST errors or missing replies

`IncompleteRead(0 bytes read)` means a REST response ended before its
expected body arrived. A successful doctor check does not rule out an
intermittent disconnect; a failed response also does not prove that a
message was never posted. The monitor checks matching Gateway receipts
and retries transient GET or nonce-enforced send failures once with curl
(if installed). Look for `Discord send confirmed by Gateway` or
`Discord REST transport error ... trying curl once` in monitor.log.
If retries expire, the draft and any confirmed fragment IDs are recorded
in `reply_outbox.rejected.json` for owner review. Check Discord before
manually resending any part; the file is not an automatic retry queue.
If the installation never uses DMs, disable their incoming replies and
polling with `python3 bin/settings.py set who.replies off --place dms
--by muse.ai` (owner notifications may still use DMs).

## Bot answers a tagged Reply but cannot see the original message

Use Discord's native Reply action on the original message, and explicitly
@mention the bot in the new message. Check the monitor log for
`Reply context for <message_id>:`. `available, count=1, snapshots=1` means
the original message arrived inside Discord's event and was carried into
the reply queue without a second REST request. `fetched=1` indicates an
exact-ID REST lookup succeeded. For longer Reply chains `count` may be
higher and `partial` means some context was recovered.

If the status is `unavailable`, `http_403` usually indicates missing channel
access or Read Message History permission; `http_404` / `deleted` indicates
an inaccessible or deleted referenced message; `empty_content` means the
message had neither readable text nor supported media/embeds. Check the
Discord application's Message Content Intent as well as channel permissions.
`fetch_failed` indicates a REST exception. Verify the updated monitor and
worker hook are both running (re-render `worker-prompt.md` and replace any
copied hook scripts after updating). No ordinary channel history is polled.

For a direct test run `python3 bin/doctor.py --wait-mention 60` and send
a fresh @mention. Do not share bot tokens, nonces, raw message content
or private logs. The diagnostic result and message ID are sufficient
to narrow down the failure.

# TROUBLESHOOTING.md: when muse-discord misbehaves

For the owner's Muse. Start with `python3 bin/doctor.py --no-dm`: it
names each problem with its fix. Below: what its problems and the
watchdog's alerts mean, and checks to run by hand.

To restart the bot: `kill "$(cat monitor.pid)"; bash watchdog.sh`.
To stop it: unregister the wake hook and the watchdog hook (either
restarts a dead monitor), then `kill "$(cat monitor.pid)"` and `pkill
-f "^python3 presence.py"`.

## What a problem means

- **The bot is not running**: run `bash watchdog.sh`. If it still
  fails, read the top of `monitor.log` (the previous run's is
  `monitor.log.1`): a Python error usually means missing packages, so
  run `bash bin/install.sh`.
- **`TOKEN REJECTED` / "Discord rejected the token"**: the token was
  reset in the Developer Portal. Ask the owner for a fresh one (Bot
  page, **Reset Token**, **Copy**) and run `bin/connect-discord.py
  --token-file` as in SETUP.md step 3. The next watchdog run starts
  the bot (the wake hook never retries a rejected token).
- **`GATEWAY DISABLED (code 4014)` / "Message Content is off"**: the
  bot can't see replies, follow-ups or replies to itself. Run
  `python3 bin/connect-discord.py --saved` (it turns the intent on, or
  prints an `OWNER STEP` to send the owner), then restart.
- **The bot looks stuck**: its main loop stopped touching
  `monitor.heartbeat` for 10+ minutes; the watchdog restarts it (the
  stuck run's log is `monitor.log.1`).
- **It can't see any channels**: it was not invited, or its role lacks
  View Channels. `python3 bin/connect-discord.py --saved` prints the
  invite link again (`INVITE:`). To keep it out of a channel, deny it
  View Channel there.
- **It can't post where it was mentioned**: give its role Send
  Messages in that channel.
- **A hook "has never run" or "last ran N minutes ago"**: register it
  again as SETUP.md step 5's table says (each hook touches a
  `.seen-<name>` file in the package dir when it runs).
- **The queue fills but nobody answers**: the wake hook isn't waking a
  worker, or its wake prompt doesn't point at this package's
  `worker-prompt.md`. An item is handed out again 10 minutes after its
  last wake.
- **`Skipping duplicate reply` in monitor.log**: two workers drafted
  the same message (two registered wake hooks, or a hook plus a
  poller). Only one reply goes out; keep one waker.
- **`WORKER PROMPT OUT OF DATE`**: render it again (UPDATING.md step
  4, "Worker prompt").
- **Couldn't DM the owner**: they block DMs from server members. In
  Discord: right-click the server icon, **Privacy Settings**, switch on
  **Direct Messages**.
- **`/settings` doesn't show up**: monitor.log says `/settings command
  created` (or `updated`) when it registers it, or `registration
  failed` (retried every minute). Restarting the Discord app helps; a
  server admin may have hidden it under Server Settings, Integrations.
  "Settings UI unavailable" means `settings_ui.py` is missing or
  failed to load (monitor.log says why).
- **The invite link fails**: on the Bot page, **Requires OAuth2 Code
  Grant** must be off; `bin/connect-discord.py` reports it.
- **Buttons and `/settings` do nothing**: the app's **Interactions
  Endpoint URL** (General Information page) must be empty.
- **Pin requests fail**: a bot invited before February 2026 lacks Pin
  Messages. In Server Settings, Roles, the bot's role, switch on **Pin
  Messages** (or invite it again).
- **It ignores a server it was added to**: none of the owners is in
  that server (or the check hasn't answered yet), so it answers only
  the owners there, and the server doesn't count as shared for DMs (a
  stranger may have added a public bot). The owner's join DM says so;
  to let it talk there, they press **Configure** and choose When it
  answers.
- **connect-discord.py exits 6**: `config.yaml` doesn't validate, and
  the script won't touch it (the running bot keeps its last good
  settings). `python3 bin/settings.py validate` names each problem.

## Keeping the token somewhere else

`token_from` in config.yaml can name another file, or `env:NAME` for
an environment variable. A variable must be set wherever the watchdog
and the wake hook run; with only the variable, only the scheduled
watchdog run can restart the monitor.

## Checks by hand

After a big change, with the owner's help where noted.
`mention_ledger.json` records how every message that addressed the bot
ended.

1. **Replies and follow-ups** (owner): reply to a bot message without
   a mention: it answers. Within 2 minutes, write again with no
   mention: it answers that too. Someone else's message doesn't count.
2. **A channel it can read but not post in**: a mention there gets no
   reply, one `Skipping replies in ...` log line and a `skipped` ledger
   entry.
3. **Restart catch-up**: `kill "$(cat monitor.pid)"` and mention the
   bot at once. The wake hook restarts it within ~10 s (`run triggered
   by the wake hook` in watchdog.log) and the reply follows.
4. **Sweep**: every ~3 minutes it rereads recent history, and logs
   `Sweep recovered lost mention ...` only when no record accounts for
   one; silence is normal.
5. **Rate limits**: during a Discord 429 storm monitor.log shows one
   `RATE LIMITED: backing off REST for Ns.` line per storm while the
   gateway keeps delivering. Restarting extends the limit.
6. **Images and video** (owner, when the runtime can make them): ask
   for an image; the reply carries it, from `generated/<message id>/`.
   Someone not in `media.who` gets a brief no.
7. **A DM from someone else** (second account): no answer (DMs are
   owners-only by default).
8. **Another server the owner is in**: invite the bot; the owner gets
   a DM naming the server and its channels, and a mention there is
   answered.
9. **Another bot**: have it mention this bot; the answer reaches it as
   a real mention, and the exchange winds down instead of looping.
