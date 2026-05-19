# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What This Repo Is

A Discord bot that relays instructions to a persistent Claude Code session running in tmux on a VPS. Each channel has distinct behavior — not all channels execute code immediately.

## Channel Behaviors

| Channel | Behavior |
|---|---|
| `#dev` | Execute immediately in Claude tmux. No gates. |
| `#deploy` | Execute in Claude tmux, then post latest commit SHA as confirmation. |
| `#features` | Log to `docs/BACKLOG.md` + create GitHub issue. No execution. React 📋. |
| `#bugs` | Claude investigates (reads logs/code), explains findings, creates GitHub issue, then asks "reply `fix it` to proceed". User replies `fix it` (as a reply to that message) to trigger the fix. |
| `#logs` | Read-only. Bot posts here: startup, completions, errors, timeouts. |

## Pending Bug Fixes

Bug fix confirmations are tracked in-memory (`pending_bug_fixes` dict). If the bot restarts, pending confirmations are lost — user would need to re-report the bug.

## Architecture

```
Discord message → bot.py → tmux send-keys → Claude Code session
                                                    ↓
Discord reply  ← bot.py ← tmux capture-pane ←  output
```

- `bot.py` — the entire bot. Runs as a systemd service (`discord-claude-agent`) as the `claude` user.
- One asyncio queue serializes all Discord instructions — Claude handles one at a time.
- Output capture: snapshot pane before sending, poll until stable for 9 seconds, diff to extract new content.
- ANSI escape codes are stripped from captured output before posting.

## Server Layout (current deployment)

| Path | Purpose |
|---|---|
| `/home/claude/discord-claude-agent/` | This repo — agent code |
| `/home/claude/discord-claude-agent/.env` | Agent secrets |
| `/home/claude/discord-claude-agent/venv/` | Python venv for bot.py |
| `/home/claude/spanishtutor/` | The app repo Claude Code works in |
| `/home/claude/spanishtutor/.env` | App secrets |
| `tmux session: claude-agent` | Persistent Claude Code session (runs as `claude` user) |
| `systemd: discord-claude-agent` | Keeps bot.py running, auto-restarts on crash |

## Key env vars (in /home/claude/discord-claude-agent/.env)

- `DISCORD_BOT_TOKEN` — Discord bot token
- `DISCORD_*_CHANNEL_ID` — five channel IDs (features, dev, deploy, bugs, logs)
- `REPO_PATH` — absolute path to the app repo Claude Code works in (e.g. `/home/claude/spanishtutor`)

## What Requires Human Intervention

- **One-time auth**: After the tmux session is created, a human must attach and complete the Claude Code browser auth flow. Auth token persists on disk across reboots.
- **Secrets**: Filling in `.env` with real values — no script can do this.
- **SSH key setup**: Must exist at `~/.ssh/id_ed25519` before running any setup scripts.

## Setup Scripts

- `scripts/bootstrap.sh SERVER_IP` — installs system deps (Node, Python, tmux, Claude CLI), creates `claude` user. Run once on a fresh server.
- `scripts/install.sh SERVER_IP APP_REPO_URL APP_REPO_PATH` — clones repos, creates venv, installs service. Run after bootstrap.

## Common Maintenance Tasks

```bash
# From local machine (mise tasks):
mise run agent-logs      # tail systemd logs
mise run agent-status    # service status
mise run agent-restart   # restart service
mise run claude          # attach to Claude tmux session
mise run secrets         # edit .env on server
```

Or directly via SSH:
```bash
ssh -i ~/.ssh/id_ed25519 root@SERVER_IP 'systemctl status discord-claude-agent'
ssh -i ~/.ssh/id_ed25519 root@SERVER_IP 'journalctl -u discord-claude-agent -f'
```

## Modifying bot.py

The bot has no tests. After editing, restart the service:
```bash
ssh -i ~/.ssh/id_ed25519 root@SERVER_IP 'systemctl restart discord-claude-agent'
```

Check logs immediately after restart to confirm it reconnected to Discord:
```bash
ssh -i ~/.ssh/id_ed25519 root@SERVER_IP 'journalctl -u discord-claude-agent -n 20 --no-pager'
```

## Known Quirks

- `tmux capture-pane` captures the visible pane — output is bounded by terminal scrollback. For very long Claude responses, the beginning may be cut off.
- The "before/after snapshot diff" approach (`last[len(before):]`) is a byte-offset diff on strings — it works but can mis-slice if the pane content wraps in unexpected ways. Good enough in practice.
- `--dangerously-skip-permissions` is required and only works for non-root users. The `claude` user exists for this reason.
- Ghostty users: prefix SSH with `TERM=xterm-256color` to avoid terminal type errors.
- If already inside a tmux session, use `tmux switch-client -t claude-agent` not `tmux attach`.
