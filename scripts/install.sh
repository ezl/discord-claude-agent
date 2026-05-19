#!/bin/bash
# Run from your local machine after bootstrap.sh.
# Clones both repos, sets up venv, installs and starts the systemd service.
#
# Usage:
#   ./scripts/install.sh SERVER_IP APP_REPO_URL APP_REPO_PATH
#
# Example:
#   ./scripts/install.sh 5.78.211.212 https://github.com/ezl/spanishtutor.git /home/claude/spanishtutor

set -e

SERVER_IP=$1
APP_REPO_URL=$2
APP_REPO_PATH=${3:-/home/claude/project}
KEY="$HOME/.ssh/id_ed25519"
AGENT_REPO="https://github.com/ezl/discord-claude-agent.git"
AGENT_PATH="/home/claude/discord-claude-agent"

if [ -z "$SERVER_IP" ] || [ -z "$APP_REPO_URL" ]; then
  echo "Usage: ./scripts/install.sh SERVER_IP APP_REPO_URL [APP_REPO_PATH]"
  echo "Example: ./scripts/install.sh 1.2.3.4 https://github.com/you/myapp.git /home/claude/myapp"
  exit 1
fi

echo "Installing on $SERVER_IP..."
echo "  Agent: $AGENT_PATH"
echo "  App:   $APP_REPO_PATH ($APP_REPO_URL)"
echo ""

ssh -i "$KEY" root@"$SERVER_IP" bash << ENDSSH
set -e

# Clone agent repo
if [ -d $AGENT_PATH/.git ]; then
  echo "Agent repo already exists, pulling latest..."
  cd $AGENT_PATH && git pull origin main -q
else
  git clone $AGENT_REPO $AGENT_PATH -q
fi
chown -R claude:claude $AGENT_PATH

# Clone app repo
if [ -d $APP_REPO_PATH/.git ]; then
  echo "App repo already exists, pulling latest..."
  cd $APP_REPO_PATH && git pull origin main -q
else
  git clone $APP_REPO_URL $APP_REPO_PATH -q
fi
chown -R claude:claude $APP_REPO_PATH

# Create venv and install agent dependencies
su - claude -c 'python3 -m venv $AGENT_PATH/venv'
su - claude -c '$AGENT_PATH/venv/bin/pip install -q -r $AGENT_PATH/requirements.txt'

# Create .env from template if not already present
if [ ! -f $AGENT_PATH/.env ]; then
  cp $AGENT_PATH/.env.example $AGENT_PATH/.env
  sed -i "s|REPO_PATH=/home/claude/project|REPO_PATH=$APP_REPO_PATH|" $AGENT_PATH/.env
  chmod 600 $AGENT_PATH/.env
  chown claude:claude $AGENT_PATH/.env
  echo ""
  echo "Created $AGENT_PATH/.env from template."
  echo "Fill in your secrets before starting the service:"
  echo "  ssh root@$SERVER_IP 'nano $AGENT_PATH/.env'"
fi

# Install systemd service
cp $AGENT_PATH/agent.service /etc/systemd/system/discord-claude-agent.service
systemctl daemon-reload
systemctl enable discord-claude-agent

echo ""
echo "Install complete."
echo ""
echo "Next steps:"
echo "  1. Fill in secrets: ssh -i ~/.ssh/id_ed25519 root@$SERVER_IP 'nano $AGENT_PATH/.env'"
echo "  2. Start the service: ssh -i ~/.ssh/id_ed25519 root@$SERVER_IP 'systemctl start discord-claude-agent'"
echo "  3. Authenticate Claude: TERM=xterm-256color ssh -i ~/.ssh/id_ed25519 root@$SERVER_IP -t \"su - claude -c 'tmux attach -t claude-agent'\""
ENDSSH

echo ""
echo "Done. Fill in secrets and start the service (see above)."
