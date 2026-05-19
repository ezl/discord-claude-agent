# discord-claude-agent

Run a persistent Claude Code agent on a VPS, controlled entirely from Discord. Send instructions in a Discord channel; Claude executes them in your repo and posts the results back.

```
You (Discord)  →  bot.py  →  tmux Claude Code session  →  your repo
                    ↑                    ↓
               Discord reply  ←  captured output
```

Estimated setup time: ~15 minutes.

---

## What You Get

- A Discord bot that accepts instructions in designated channels (`#dev`, `#features`, `#deploy`, `#bugs`)
- Claude Code running persistently on a VPS in a tmux session, with full context between instructions
- A `#logs` channel that records every instruction and result
- ⏳/✅/❌ reactions on each message showing status
- Auto-restart on crash via systemd; auth token survives reboots

---

## Prerequisites

**On your local machine:**
- SSH key at `~/.ssh/id_ed25519` — generate with `ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519` if missing
- [mise](https://mise.jdx.dev) installed (`curl https://mise.run | sh`)
- [gh](https://cli.github.com) installed (for GitHub operations, optional)

**Accounts needed:**
- A VPS provider (guide uses Hetzner — CPX11, ~$7/mo)
- Discord (with Developer Mode enabled)
- Anthropic (for Claude API key, at console.anthropic.com)

---

## Setup

### Step 1: Provision a Server

Recommended: [Hetzner Cloud](https://console.hetzner.com)
- Type: Shared → Regular → CPX11 (2 vCPU, 2GB RAM)
- Location: us-west (Hillsboro, OR) — best availability for new accounts
- Image: Ubuntu 24.04 or 26.04
- Add your SSH public key (`cat ~/.ssh/id_ed25519.pub`)

Note the server IP.

### Step 2: Bootstrap

Installs system dependencies and creates the non-root `claude` user:

```bash
./scripts/bootstrap.sh YOUR_SERVER_IP
```

This installs: Python 3, Node.js 20, tmux, mise, Claude Code CLI. Creates a `claude` OS user (required — Claude Code's `--dangerously-skip-permissions` flag is blocked for root).

### Step 3: Create a Discord Server and Bot

1. Create a Discord server with five text channels: `#features`, `#dev`, `#deploy`, `#bugs`, `#logs`
2. Enable Developer Mode: User Settings → Advanced → Developer Mode
3. Right-click each channel → Copy Channel ID (save all five)
4. Go to [discord.com/developers/applications](https://discord.com/developers/applications) → New Application
5. Bot → Reset Token → copy the token
6. Enable **Message Content Intent** under Privileged Gateway Intents
7. OAuth2 → URL Generator → Scopes: `bot`, Permissions: View Channels + Send Messages + Read Message History → open the URL and add the bot to your server

### Step 4: Install Repos and Service

```bash
./scripts/install.sh YOUR_SERVER_IP https://github.com/YOU/YOUR_APP_REPO.git /home/claude/yourapp
```

This clones both this agent repo and your app repo onto the server, creates the Python venv, and installs the `discord-claude-agent` systemd service.

### Step 5: Fill in Secrets

```bash
ssh -i ~/.ssh/id_ed25519 root@YOUR_SERVER_IP 'nano /home/claude/discord-claude-agent/.env'
```

Required values (see `.env.example` for the full list):

| Variable | Where to get it |
|---|---|
| `DISCORD_BOT_TOKEN` | Discord Developer Portal → your app → Bot → Reset Token |
| `DISCORD_*_CHANNEL_ID` | Right-click channel in Discord → Copy Channel ID |
| `ANTHROPIC_API_KEY` | console.anthropic.com → API Keys |
| `REPO_PATH` | Already set by install.sh — path to your app repo on the server |

After filling in secrets, start the service:

```bash
ssh -i ~/.ssh/id_ed25519 root@YOUR_SERVER_IP 'systemctl start discord-claude-agent'
```

### Step 6: Authenticate Claude Code (One-Time Manual Step)

This must be done once, by a human, in a terminal:

```bash
# Attach to the Claude tmux session
TERM=xterm-256color ssh -i ~/.ssh/id_ed25519 root@YOUR_SERVER_IP -t "su - claude -c 'tmux attach -t claude-agent'"
```

Inside the session:
1. Select a theme (e.g. `1`)
2. Select login option `1` (Claude.ai)
3. A URL appears — open it in your browser and authenticate
4. Return to the terminal; wait for the Claude prompt
5. Confirm you see `bypass permissions on` in the footer
6. Detach: `Ctrl+B` then `D`

Auth token persists on disk — you won't need to redo this after reboots.

### Step 7: Test

Send a message in `#dev` on your Discord server:

```
what files are in this repo?
```

Expected: ⏳ reaction appears immediately, Claude's reply posts within ~30 seconds, ✅ replaces ⏳.

---

## Day-to-Day Commands

Add your server IP to `.env` (as `SERVER_IP`) then use mise tasks:

```bash
mise run agent-logs      # tail bot logs in real time
mise run agent-status    # check if service is running
mise run agent-restart   # restart the bot service
mise run claude          # attach to Claude's tmux session on the server
mise run secrets         # edit .env on the server
mise run secrets-show    # list secret keys (no values shown)
```

Or directly via SSH:

```bash
ssh -i ~/.ssh/id_ed25519 root@SERVER_IP 'systemctl status discord-claude-agent'
ssh -i ~/.ssh/id_ed25519 root@SERVER_IP 'journalctl -u discord-claude-agent -f'
```

---

## Restart After Reboot

The systemd service restarts automatically. The Claude tmux session does not — recreate it if it's gone:

```bash
# Check
ssh -i ~/.ssh/id_ed25519 root@SERVER_IP "su - claude -c 'tmux list-sessions'"

# Recreate if missing
ssh -i ~/.ssh/id_ed25519 root@SERVER_IP "su - claude -c 'tmux new-session -d -s claude-agent -c /home/claude/yourapp && tmux send-keys -t claude-agent \"claude --dangerously-skip-permissions\" Enter'"
```

Auth usually persists — attach to check, and only redo the browser auth flow if Claude prompts for it.

---

## Pointing to a Different App Repo

1. Update `REPO_PATH` in `/home/claude/discord-claude-agent/.env`
2. Clone the new repo on the server
3. Kill and recreate the Claude tmux session pointing to the new directory
4. Restart the service: `systemctl restart discord-claude-agent`

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `--dangerously-skip-permissions cannot be used with root` | Claude must run as non-root. bootstrap.sh creates the `claude` user for this. |
| `missing or unsuitable terminal: xterm-ghostty` | Prefix SSH with `TERM=xterm-256color` |
| `sessions should be nested with care` | Already inside tmux — use `tmux switch-client -t claude-agent` instead of `attach` |
| Bot replies "Done (no output)" | Claude session not running or stuck on a prompt — attach and check |
| Bot offline in Discord | `systemctl status discord-claude-agent` then `mise run agent-logs` |
| Instructions go to bash shell instead of Claude | Claude session died — recreate it (see Restart section) |
| Auth prompt appears in Claude session | Complete browser auth flow, then detach |
