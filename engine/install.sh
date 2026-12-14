#!/bin/sh
# Makes the `ctx` command available on this Mac. Agents use it through MCP (`ctx mcp`); no skill is installed.
# Everything points back to this repo, so code changes here apply everywhere at once.
# Undo: rm ~/.local/bin/ctx
set -e
ENGINE="$(cd "$(dirname "$0")" && pwd)"

mkdir -p "$HOME/.local/bin"
cat > "$HOME/.local/bin/ctx" <<EOF
#!/bin/sh
PYTHONPATH="$ENGINE\${PYTHONPATH:+:\$PYTHONPATH}" exec python3 -m ctx "\$@"
EOF
chmod +x "$HOME/.local/bin/ctx"
echo "command: $HOME/.local/bin/ctx"
