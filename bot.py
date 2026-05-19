import discord
import asyncio
import subprocess
import os
import re
import time
import json
import urllib.request
import urllib.error
from datetime import datetime
from dotenv import load_dotenv

load_dotenv(dotenv_path=os.path.join(os.path.dirname(__file__), '.env'))

TOKEN = os.getenv("DISCORD_BOT_TOKEN")
REPO_PATH = os.getenv("REPO_PATH", "/home/claude/project")
TMUX_SESSION = "claude-agent"
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "")
GITHUB_REPO = os.getenv("GITHUB_REPO", "")

ACTION_CHANNELS = {
    int(os.getenv("DISCORD_FEATURES_CHANNEL_ID")): "features",
    int(os.getenv("DISCORD_DEV_CHANNEL_ID")): "dev",
    int(os.getenv("DISCORD_DEPLOY_CHANNEL_ID")): "deploy",
    int(os.getenv("DISCORD_BUGS_CHANNEL_ID")): "bugs",
}
LOGS_CHANNEL_ID = int(os.getenv("DISCORD_LOGS_CHANNEL_ID"))

# Tracks bug reports awaiting "fix it" confirmation: {channel_id: {message_id: original_report}}
pending_bug_fixes = {}

intents = discord.Intents.default()
intents.message_content = True
client = discord.Client(intents=intents)
queue = asyncio.Queue()


# ─── tmux helpers ─────────────────────────────────────────────────────────────

def strip_ansi(text: str) -> str:
    return re.sub(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])', '', text)


def tmux_run(cmd: list) -> str:
    result = subprocess.run(["tmux"] + cmd, capture_output=True, text=True)
    return result.stdout


def capture_pane() -> str:
    raw = tmux_run(["capture-pane", "-t", TMUX_SESSION, "-p", "-e"])
    return strip_ansi(raw)


def session_exists() -> bool:
    result = subprocess.run(["tmux", "has-session", "-t", TMUX_SESSION], capture_output=True)
    return result.returncode == 0


def ensure_claude_session():
    if session_exists():
        return
    subprocess.run(["tmux", "new-session", "-d", "-s", TMUX_SESSION, "-c", REPO_PATH])
    subprocess.run(["tmux", "send-keys", "-t", TMUX_SESSION,
                    "claude --dangerously-skip-permissions", "Enter"])
    time.sleep(5)


async def send_to_claude(instruction: str, timeout: int = 300) -> str:
    ensure_claude_session()
    before = capture_pane()
    subprocess.run(["tmux", "send-keys", "-t", TMUX_SESSION, instruction, "Enter"])
    await asyncio.sleep(5)
    deadline = time.time() + timeout
    last = capture_pane()
    stable = 0
    while time.time() < deadline:
        await asyncio.sleep(3)
        current = capture_pane()
        if current == last:
            stable += 1
            if stable >= 3:
                break
        else:
            stable = 0
            last = current
    new_content = last[len(before):].strip()
    return new_content or last.strip() or "Done (no output)."


def chunk(text: str, size: int = 1900):
    return [text[i:i+size] for i in range(0, len(text), size)]


def latest_commit_sha() -> str:
    result = subprocess.run(
        ["git", "-C", REPO_PATH, "log", "--oneline", "-1"],
        capture_output=True, text=True
    )
    return result.stdout.strip() or "unknown"


# ─── GitHub issue creation ────────────────────────────────────────────────────

def create_github_issue(title: str, body: str, labels: list) -> str:
    if not GITHUB_TOKEN or not GITHUB_REPO:
        return None
    url = f"https://api.github.com/repos/{GITHUB_REPO}/issues"
    data = json.dumps({"title": title, "body": body, "labels": labels}).encode()
    req = urllib.request.Request(url, data=data, method="POST", headers={
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    try:
        with urllib.request.urlopen(req) as resp:
            issue = json.loads(resp.read())
            return issue.get("html_url")
    except urllib.error.HTTPError as e:
        print(f"GitHub API error: {e.code} {e.read()}")
        return None


def append_to_backlog(tag: str, text: str):
    backlog_path = os.path.join(REPO_PATH, "docs", "BACKLOG.md")
    os.makedirs(os.path.dirname(backlog_path), exist_ok=True)
    entry = f"\n- [{tag}] {datetime.utcnow().strftime('%Y-%m-%d')} — {text}\n"
    with open(backlog_path, "a") as f:
        f.write(entry)


# ─── Channel handlers ─────────────────────────────────────────────────────────

async def handle_dev(message, instruction: str, logs):
    """Execute immediately in Claude, no gates."""
    result = await asyncio.wait_for(send_to_claude(instruction), timeout=300)
    await message.remove_reaction("⏳", client.user)
    await message.add_reaction("✅")
    for part in chunk(result):
        await message.reply(f"```\n{part}\n```")
    if logs:
        await logs.send(f"[#dev] `{instruction[:100]}` → done")


async def handle_deploy(message, instruction: str, logs):
    """Execute, then confirm with commit SHA."""
    result = await asyncio.wait_for(send_to_claude(instruction), timeout=300)
    sha = latest_commit_sha()
    await message.remove_reaction("⏳", client.user)
    await message.add_reaction("✅")
    for part in chunk(result):
        await message.reply(f"```\n{part}\n```")
    await message.reply(f"📦 Latest commit: `{sha}`")
    if logs:
        await logs.send(f"[#deploy] `{instruction[:100]}` → done | commit: `{sha}`")


async def handle_feature(message, instruction: str, logs):
    """Log to backlog + create GitHub issue. No execution."""
    append_to_backlog("FEATURE", instruction)
    issue_url = create_github_issue(
        title=f"[Feature] {instruction[:80]}",
        body=f"**Requested via Discord**\n\n{instruction}",
        labels=["enhancement"],
    )
    await message.remove_reaction("⏳", client.user)
    await message.add_reaction("📋")
    reply = f"Logged to backlog."
    if issue_url:
        reply += f" GitHub issue: {issue_url}"
    await message.reply(reply)
    if logs:
        await logs.send(f"[#features] logged: `{instruction[:100]}`" + (f" → {issue_url}" if issue_url else ""))


async def handle_bug(message, instruction: str, logs):
    """Investigate, explain, ask for confirmation to fix."""
    investigate_prompt = (
        f"A bug has been reported: {instruction}\n\n"
        f"Investigate by reading the relevant logs and source code. "
        f"Form a hypothesis about the cause. "
        f"Reply with: (1) what you found, (2) the likely cause, (3) what a fix would involve. "
        f"Be concise. Do NOT make any code changes yet."
    )
    result = await asyncio.wait_for(send_to_claude(investigate_prompt), timeout=300)

    # Log to backlog
    append_to_backlog("BUG", instruction)

    # Create GitHub issue
    issue_url = create_github_issue(
        title=f"[Bug] {instruction[:80]}",
        body=f"**Reported via Discord**\n\n{instruction}\n\n---\n\n**Investigation:**\n{result}",
        labels=["bug"],
    )

    await message.remove_reaction("⏳", client.user)
    await message.add_reaction("🔍")

    for part in chunk(result):
        await message.reply(f"```\n{part}\n```")

    confirmation_msg = await message.reply(
        f"{'GitHub issue: ' + issue_url if issue_url else 'Logged to backlog.'}\n\n"
        f"Reply **`fix it`** to this message to proceed with the fix, or ignore to leave it."
    )

    # Store pending fix keyed by channel so we can detect the follow-up
    if message.channel.id not in pending_bug_fixes:
        pending_bug_fixes[message.channel.id] = {}
    pending_bug_fixes[message.channel.id][confirmation_msg.id] = instruction

    if logs:
        await logs.send(f"[#bugs] investigated: `{instruction[:100]}`" + (f" → {issue_url}" if issue_url else ""))


async def handle_bug_fix_confirmation(message, logs):
    """User replied 'fix it' — execute the fix."""
    channel_pending = pending_bug_fixes.get(message.channel.id, {})

    # Find the original bug report this reply references
    original_bug = None
    if message.reference and message.reference.message_id in channel_pending:
        original_bug = channel_pending.pop(message.reference.message_id)

    if not original_bug:
        return False  # Not a fix confirmation we're tracking

    await message.add_reaction("⏳")
    fix_prompt = (
        f"Now fix this bug: {original_bug}\n\n"
        f"Make the necessary code changes, test if possible, and push to GitHub."
    )
    result = await asyncio.wait_for(send_to_claude(fix_prompt), timeout=300)
    sha = latest_commit_sha()
    await message.remove_reaction("⏳", client.user)
    await message.add_reaction("✅")
    for part in chunk(result):
        await message.reply(f"```\n{part}\n```")
    await message.reply(f"🔧 Fix applied. Latest commit: `{sha}`")
    if logs:
        await logs.send(f"[#bugs] fix applied for: `{original_bug[:100]}` | commit: `{sha}`")
    return True


# ─── Queue processor ──────────────────────────────────────────────────────────

async def process_queue():
    while True:
        message, instruction, channel_type = await queue.get()
        logs = client.get_channel(LOGS_CHANNEL_ID)
        try:
            if channel_type == "dev":
                await handle_dev(message, instruction, logs)
            elif channel_type == "deploy":
                await handle_deploy(message, instruction, logs)
            elif channel_type == "features":
                await handle_feature(message, instruction, logs)
            elif channel_type == "bugs":
                await handle_bug(message, instruction, logs)
        except asyncio.TimeoutError:
            await message.remove_reaction("⏳", client.user)
            await message.add_reaction("❌")
            await message.reply("Timed out after 5 minutes.")
            if logs:
                await logs.send(f"[#{channel_type}] `{instruction[:100]}` → timed out")
        except Exception as e:
            await message.remove_reaction("⏳", client.user)
            await message.add_reaction("❌")
            await message.reply(f"Error: {e}")
            if logs:
                await logs.send(f"[#{channel_type}] `{instruction[:100]}` → error: {e}")
        finally:
            queue.task_done()


# ─── Discord events ───────────────────────────────────────────────────────────

@client.event
async def on_ready():
    logs = client.get_channel(LOGS_CHANNEL_ID)
    print(f"Agent online as {client.user}")
    ensure_claude_session()
    asyncio.create_task(process_queue())
    if logs:
        await logs.send("Agent online. Claude session ready.")


@client.event
async def on_message(message):
    if message.author == client.user:
        return

    logs = client.get_channel(LOGS_CHANNEL_ID)

    # Check for "fix it" reply in #bugs channel
    bugs_channel_id = next(
        (cid for cid, ctype in ACTION_CHANNELS.items() if ctype == "bugs"), None
    )
    if (message.channel.id == bugs_channel_id
            and message.content.strip().lower() == "fix it"
            and message.reference):
        handled = await handle_bug_fix_confirmation(message, logs)
        if handled:
            return

    if message.channel.id not in ACTION_CHANNELS:
        return
    instruction = message.content.strip()
    if not instruction:
        return

    channel_type = ACTION_CHANNELS[message.channel.id]
    await message.add_reaction("⏳")
    if not queue.empty():
        await message.reply("Queued — Claude is finishing a previous instruction.")
    await queue.put((message, instruction, channel_type))


client.run(TOKEN)
