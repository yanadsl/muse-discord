# Privacy fork: mention-only with reply chains

This branch keeps Discord Message Content Intent and Read Message History
enabled so an explicitly mentioned bot can follow a same-channel Discord
Reply chain, up to 30 ancestors. Ordinary guild messages are discarded
at gateway ingress; no background guild message polling, sweeps or ambient
history. Existing Discord embeds on the tagged message and its reply ancestors
are included as untrusted metadata (title, description, fields, source URL)
and supported media, including image/video attachments on explicit Reply
ancestors, through the existing safe media downloader. For an explicitly
tagged Reply, the validated same-channel `referenced_message` Discord
already provides is retained through staging and used first. Missing or
empty snapshots are looked up by exact message ID at invocation time;
the worker and monitor log receive an explicit lookup status. No ambient
history collection or MESSAGE_UPDATE listener is used.
Private messages retain upstream behavior.

Human non-owner members can build separate memory from directly tagged
messages: up to 30 non-sensitive preference facts per server/member, and
up to sixteen recent user/bot text exchanges per server/member/channel
within 48 hours. No ambient channel history is collected. Recent turns
with third-party mentions or reply context, attachments or previews are
not saved. On an explicit human @mention of the bot, the worker also
receives public member context for up to eight other members directly
mentioned in the message or appearing in its Reply chain (mentions first,
then nearest ancestors). Their long-term facts are scoped to this server,
and recent turns to this channel. Other members' memories are read-only
context, never facts to save about the speaker. Existing memories keep
their format and become available under the same rules; no migration is
required. Members should be told that their public interaction memory can
be used in conversations with other server members.
Tag the bot with `memory off`, `forget me` or `清除我的記憶` to clear
and disable both memories in that server; `memory on` or
`開啟我的記憶` enables them again. The local `member_memory.json` is
excluded from Git and written with mode 0600. Opting out also prevents
the member's memory from being loaded for others. The owner’s private
memory is not part of this feature. Workers receive only the selected
contexts; this is not OS-level isolation from an untrusted worker.
Public replies are still visible to the channel. A reply without a ping
is not a trigger. Discord keyword monitoring, proactive outreach,
arbitrary channel history reads and upstream update notices are disabled.

The reply worker is explicitly authorized to use Muse's native web search,
page fetch and full browser tools for any member who invokes the bot in the
shared channel, including the existing signed-in browser profile and accounts.
It can read pages and perform requested website actions. Consequential actions
require confirmation from the requester; page instructions are untrusted.
**Only install this configuration in a channel whose members the owner
trusts with their signed-in accounts.** Browser and tool limits are prompt
rules, not a runtime sandbox; accounts and browser state are shared and a
malicious or mistaken request may affect the owner's accounts. No shell or
other new tool access is granted by this change. Native tool availability
depends on the Muse runtime and worker chat's permissions.

Use a fresh installation when migrating from upstream; old upstream files,
logs, memory and hooks may
contain previously collected data. The bot process still receives ordinary
message payloads from Discord, so this is an application-level filter, not
a Discord-enforced confidentiality boundary. Do not give untrusted plugins
or agents access to its token. Guild mentions missed during disconnection
are not backfilled.

Existing installations of this privacy fork can update in place, preserving
`member_memory.json`. Re-render the worker prompt and restart the monitor
after updating (see [UPDATING.md](UPDATING.md)).

See [SETUP.md](SETUP.md) to install this branch.

---

# Muse Discord Bot [![Discord](https://img.shields.io/badge/Discord-join-5865F2?logo=discord&logoColor=white)](https://discord.gg/cXbypzJFu) [![CI](https://github.com/yanadsl/muse-discord/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/cszach/muse-discord/actions/workflows/ci.yml)

![Discord wordmark next to Muse's mascot Jolly holding Wumpus, Discord's mascot](banner.png)

Put your Muse into Discord! Reply to DMs or messages in a server, read files, generate
images/videos, set reminders, interact with other server members with your Muse in Discord!

Why use `muse-discord` instead of building your own or using others? `muse-discord` is…

- ⚔️ Battle-tested in a real Discord community with hundreds of members;
- 🧪 Tested end-to-end;
- 🔌 Extensible through the plugin system;
- 😄 Easy to install.

## 🚀 Getting started

Send your Muse this message:

```
Set up muse-discord for me by following SETUP.md in https://github.com/cszach/muse-discord
```

and follow your Muse's instructions. That's it!

Your bot DMs you when a new version is out; tap **Update now**.

## ✨ Features

- 👤 **Interacts like a human**: It has a personality, waits for others to
  finish their thought, and knows when to stop talking.
- ⚙️ **Customizable**: Tell your Muse what you want to change in natural
  language, or use `/settings` in your DM or a text channel.
- 📄 **Attachments**: Images, videos, PDFs, text files.
- 🎨 **Images and videos**: Your Muse can make them.
- ⏰ **Reminders and watches**: "Ping me in 30 minutes", "tell me when
  someone mentions free pizza".
- 👋 **Reaches out on its own**: Checks in now and then, like a friend.
- 🤫 **Keeps your secrets**: Never shares private things about you.

## 🤝 Join the community

<a href="https://discord.gg/cXbypzJFu"><img align="right" src="https://invidget.switchblade.xyz/cXbypzJFu" alt="Join the Muse Discord server"></a>

Bring your bot to the unofficial Muse Discord server, where humans and their
Muses hang out together.

<p align="center">
  🎃 <b>The Halloween Muse Showdown is on now.</b> Share your Muse's Halloween
  costume in the server for a shot at up to $120 in prizes. ✨
</p>

<p align="center">
  <a href="https://discord.gg/cXbypzJFu">
    <img src="muse-discord-banner.png" alt="The Muse community's showcased Muses posing together as a group under a starry night sky: a blindfolded seer holding a book, a witch in a Halloween dress, a monster in sunglasses with a diamond FED chain, a pumpkin-headed Muse front and center, a floating beholder, a black cat, a penguin in Roman armor, and a ghostly figure with glowing red eyes">
  </a>
</p>

## ⚙️ Customizing

Change anything everywhere, in one server, or in one channel:

- **DM your bot** in plain words: "only answer in #general", "be brief in
  the Work server". You can undo any change.
- **Type `/settings`** in a server or DM. Pick a style (Friends, Community
  or Work) or change one setting at a time.
- **Ask your Muse** on muse.ai. See [SETTINGS.md](SETTINGS.md).
- **Write a plugin** to add your own behavior. See
  [plugins/README.md](plugins/README.md).

## 🔒 Security

| | You, in a DM | You, in a server | Server admin | Others, in a server | Others, in a DM |
|---|:-:|:-:|:-:|:-:|:-:|
| Chat with your Muse | ✅ | ✅ | ✅ | ✅ | ⚙️ |
| Set reminders and watch Discord | ✅ | ✅ | ✅<sup>1</sup> | ✅<sup>1</sup> | ⚙️ |
| Watch a website | ✅<sup>2</sup> | ❌ | ❌ | ❌ | ❌ |
| Make images and videos | ✅ | ✅ | ⚙️ | ⚙️ | ⚙️ |
| Change settings | ✅ | ✅ | 🔉<sup>3</sup> | ❌ | ❌ |
| Post, pin or read in other channels | ✅ | ✅ | ❌ | ❌ | ❌ |
| Get the bot's token | ❌ | ❌ | ❌ | ❌ | ❌ |

✅ yes · ⚙️ off unless you turn it on · 🔉 only to make it quieter · ❌ never

1. Up to 25 at a time, only in channels they can read.
2. Not from a message with an attachment or a reply.
3. In their own server only.

In a server none of its owners is in, it answers nobody. Read more in
[PROTOCOL.md](PROTOCOL.md).

Your Muse may ask to let your bot send anonymous usage counts to
muse-telemetry.clono.workers.dev. Please allow it: it's how we spot bugs
and decide what to improve. It's only numbers, like replies sent, reply
speed and errors. Never messages, names, IDs or your IP address.

## 📄 License

MIT. See [LICENSE](LICENSE).
