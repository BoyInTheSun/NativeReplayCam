#!/usr/bin/env bash
# NativeReplayCam devcontainer setup (runs once after the container is created).
set -euo pipefail

WORKSPACE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# The image ships a pre-configured venv (managed with `uv`, which does NOT seed
# pip inside it) with all of Home Assistant's runtime dependencies, but not the
# `homeassistant` package itself. Use `uv pip` to install into that venv.
if ! python -c "import homeassistant" 2>/dev/null; then
  echo "Installing Home Assistant core..."
  uv pip install homeassistant
fi

# Dev tooling: ruff + pytest.
uv pip install --quiet -r "$WORKSPACE_DIR/requirements_dev.txt"

# Expose this repository as a custom component inside the Home Assistant config.
mkdir -p /config/custom_components
ln -sfn "$WORKSPACE_DIR/custom_components/nativereplaycam" \
  /config/custom_components/nativereplaycam

# Seed a default configuration.yaml on first start.
if [ ! -f /config/configuration.yaml ]; then
  cp "$WORKSPACE_DIR/.devcontainer/configuration.yaml" /config/configuration.yaml
fi

echo ""
echo "NativeReplayCam devcontainer is ready."
echo "  - Tasks: Run Task -> 'Run Home Assistant'"
echo "    then open http://localhost:8123"
echo "  - Tasks: Run Task -> 'Run go2rtc'  (for WebRTC live view / two-way audio)"
echo "  - Install more packages inside the venv with:  uv pip install <name>"
