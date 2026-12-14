# Set up `ctx` on my Mac

Paste everything below into your agent.

---

Install the tool `ctx` for me. It searches my past AI chats and runs only on my Mac.

Rules:
- Only do the steps here. If a step fails, stop and show me the error.
- When you edit a config file, add only the `ctx` entry. Keep everything else. Make a copy of the file first. Do not print the file, it may hold secrets.

## Steps
1. Check `python3 --version` works. You need macOS and Python 3.9 or newer.
2. Get the code: `git clone https://github.com/jigar225/context-engine.git ~/ctx` (if `~/ctx` is already there, run `git -C ~/ctx pull`).
3. Run `sh ~/ctx/engine/install.sh`.
4. Set up search by meaning: tell me it downloads a small model and its runner (about 260 MB on disk), then run `sh ~/ctx/engine/model.sh`. If it fails, show me the error and go on; `ctx` then searches by exact words only.
5. Run `~/.local/bin/ctx build`, then `~/.local/bin/ctx stats`. Tell me the number of chats it found.
6. Connect the agents I use. Ask me which: Claude Code, Codex, OpenCode. Use my full home path, not `~`.

   **Claude Code:** `claude mcp add --scope user ctx -- "$HOME/.local/bin/ctx" mcp`
   If there is no `claude` command, add this under `mcpServers` in `~/.claude.json`:
   `"ctx": {"type": "stdio", "command": "/Users/ME/.local/bin/ctx", "args": ["mcp"]}`

   **Codex:** `codex mcp add ctx -- "$HOME/.local/bin/ctx" mcp`
   If there is no `codex` command, add this to `~/.codex/config.toml`:
   ```toml
   [mcp_servers.ctx]
   command = "/Users/ME/.local/bin/ctx"
   args = ["mcp"]
   ```

   **OpenCode:** add this under `mcp` in `~/.config/opencode/opencode.json`:
   `"ctx": {"type": "local", "command": ["/Users/ME/.local/bin/ctx", "mcp"]}`

7. Tell me what you changed. Then tell me to **open a new chat** in my project and paste `~/ctx/prompt/prompt.md` (the test).
