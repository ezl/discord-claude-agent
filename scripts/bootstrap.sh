#!/bin/bash
# Run from your local machine: ./scripts/bootstrap.sh YOUR_SERVER_IP
# Sets up a fresh Ubuntu server with all dependencies for a remote Claude Code agent.

set -e

SERVER_IP=$1
KEY="$HOME/.ssh/id_ed25519"

if [ -z "$SERVER_IP" ]; then
  echo "Usage: ./scripts/bootstrap.sh YOUR_SERVER_IP"
  exit 1
fi

echo "Bootstrapping $SERVER_IP..."

ssh -i $KEY root@$SERVER_IP bash << 'ENDSSH'
set -e

apt update && apt upgrade -y
apt install -y python3 python3-pip python3-venv git curl tmux

# Node.js 20
curl -fsSL https://deb.nodesource.com/setup_20.x | bash -
apt install -y nodejs

# mise
curl -fsSL https://mise.run | sh
echo 'eval "$(/root/.local/bin/mise activate bash)"' >> ~/.bashrc
echo 'export PATH=/root/.local/bin:$PATH' >> ~/.bashrc

# Claude Code CLI
npm install -g @anthropic-ai/claude-code

# Non-root user for Claude (required — --dangerously-skip-permissions blocked for root)
useradd -m -s /bin/bash claude
mkdir -p /home/claude/.ssh
cp /root/.ssh/authorized_keys /home/claude/.ssh/
chown -R claude:claude /home/claude/.ssh
chmod 700 /home/claude/.ssh && chmod 600 /home/claude/.ssh/authorized_keys

# Allow claude user to manage the agent service without password
echo 'claude ALL=(ALL) NOPASSWD: /bin/systemctl restart discord-claude-agent, /bin/systemctl status discord-claude-agent, /bin/systemctl stop discord-claude-agent' >> /etc/sudoers

node --version
python3 --version
claude --version

echo "Bootstrap complete."
ENDSSH

echo ""
echo "Next: clone your repos and configure secrets."
echo "See README.md for full instructions."
