#!/bin/bash
#
# WhatsApp Export Unpacker - Installation Script
# Sets up virtual environment using uv and installs dependencies
#

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "=========================================="
echo "  WhatsApp Export Unpacker - Installer"
echo "=========================================="
echo

# Check for uv
if ! command -v uv &> /dev/null; then
    echo "Error: uv is not installed."
    echo "Install it with: curl -LsSf https://astral.sh/uv/install.sh | sh"
    exit 1
fi

echo "[1/4] Creating virtual environment with uv..."
uv venv .venv

echo "[2/4] Installing dependencies..."
uv pip install -r requirements.txt

echo "[3/4] Setting up environment file..."
if [ ! -f .env ]; then
    if [ -f .env.example ]; then
        cp .env.example .env
        echo "  Created .env from .env.example"
        echo "  Edit .env to add your OPENAI_API_KEY for voice transcription"
    else
        echo "OPENAI_API_KEY=" > .env
        echo "  Created empty .env file"
        echo "  Add your OPENAI_API_KEY for voice transcription"
    fi
else
    echo "  .env already exists, skipping"
fi

echo "[4/4] Making wrapper script executable..."
chmod +x wa-unpack

echo
echo "=========================================="
echo "  Installation complete!"
echo "=========================================="
echo
echo "Usage:"
echo "  ./wa-unpack                      # Start the web UI"
echo
echo "Then open http://127.0.0.1:5000 in your browser."
echo
echo "Note: Edit .env to add your OPENAI_API_KEY for voice transcription."
echo
