# ctx: search your past AI chats

You told an agent something last week. A new chat does not know it. `ctx` lets the new chat find it.

It reads your Claude Code, Codex and OpenCode chats on your Mac, keeps a small cleaned copy, and gives your agent three tools:

| Tool | What it does |
|---|---|
| `search_past_chats` | find what was asked or decided about a topic |
| `list_past_chats` | recent chats, for "continue where we left off" |
| `read_past_chat` | read one chat with line numbers |

This is an early test version. We want your review.

## Your data
- Everything is stored in `~/.orka-context/` on your Mac. `ctx` sends nothing anywhere.
- Common secrets (keys, tokens) are removed from the copy. This is not perfect.
- What your agent reads from it goes to your model provider, like anything else your agent reads.

## Install
Easy way: paste [prompt/setup.md](prompt/setup.md) into your agent. Or do it by hand (needs macOS and `python3`):

```bash
git clone https://github.com/jigar225/context-engine.git ~/ctx
```

```bash
sh ~/ctx/engine/install.sh
```

Search by meaning (downloads a small model and its runner, about 260 MB on disk). Without it `ctx` only matches words:

```bash
sh ~/ctx/engine/model.sh
```

First build (reads your old chats, can take a minute or two):

```bash
~/.local/bin/ctx build
```

## Connect your agent
Claude Code:

```bash
claude mcp add --scope user ctx -- "$HOME/.local/bin/ctx" mcp
```

Codex:

```bash
codex mcp add ctx -- "$HOME/.local/bin/ctx" mcp
```

OpenCode, in `~/.config/opencode/opencode.json`, use your full home path:

```json
{ "mcp": { "ctx": { "type": "local", "command": ["/Users/YOU/.local/bin/ctx", "mcp"] } } }
```

Then open a **new** chat.

## Test it and send us the result
Follow [prompt/prompt.md](prompt/prompt.md). It takes about 15 minutes. The report has numbers only, and you read it before you send it.

## Remove

```bash
claude mcp remove --scope user ctx
```

```bash
codex mcp remove ctx
```

```bash
rm -rf ~/.local/bin/ctx ~/.orka-context ~/ctx
```
