#!/usr/bin/env bash
# Sets up Nabla Poker in this directory: virtual environment, dependencies and,
# optionally, a systemd user service.   Usage: ./install.sh
set -euo pipefail
cd "$(dirname "$0")"
DIR="$(pwd)"

command -v python3 >/dev/null || { echo "python3 is required (3.10 or newer)"; exit 1; }
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || { echo "Python 3.10 or newer is required"; exit 1; }

if [ ! -d .venv ]; then
  python3 -m venv .venv || { echo "Could not create a virtual environment (on Debian/Ubuntu: apt install python3-venv)"; exit 1; }
fi
.venv/bin/pip install --quiet --upgrade pip
.venv/bin/pip install --quiet -r requirements.txt
echo "Dependencies installed."

cat > run-openpoker.sh <<EOF
#!/usr/bin/env bash
cd "$DIR"
exec .venv/bin/python run.py "\$@"
EOF
chmod +x run-openpoker.sh
echo "Start the server with ./run-openpoker.sh (http://127.0.0.1:5187)"

if command -v systemctl >/dev/null && systemctl --user show-environment >/dev/null 2>&1; then
  read -r -p "Install a systemd user service (starts at boot)? [y/N] " answer
  if [[ "$answer" =~ ^[Yy]$ ]]; then
    mkdir -p "$HOME/.config/systemd/user"
    sed "s|@DIR@|$DIR|g" deploy/openpoker.service > "$HOME/.config/systemd/user/openpoker.service"
    systemctl --user daemon-reload
    systemctl --user enable --now openpoker
    echo "Service started. Logs: journalctl --user -u openpoker -f"
    echo "To keep it running after you log out: sudo loginctl enable-linger $USER"
  fi
fi
