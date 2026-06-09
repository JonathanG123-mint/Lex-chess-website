#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# setup_cron.sh — Install George's daily 8 AM cron job (Linux / macOS)
#
# Usage:
#   chmod +x setup_cron.sh
#   ./setup_cron.sh
#
# To remove:
#   crontab -l | grep -v "george/main.py" | crontab -
# ---------------------------------------------------------------------------

set -euo pipefail

GEORGE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="$(command -v python3 || command -v python)"
LOG_FILE="${GEORGE_DIR}/logs/cron.log"

if [[ -z "$PYTHON" ]]; then
    echo "ERROR: python3 / python not found in PATH." >&2
    exit 1
fi

# Build cron line — 08:00 every day, logging to cron.log
CRON_LINE="0 8 * * * cd \"${GEORGE_DIR}\" && ${PYTHON} main.py >> \"${LOG_FILE}\" 2>&1"

# Append only if not already present
if crontab -l 2>/dev/null | grep -qF "george/main.py"; then
    echo "Cron job already exists. No changes made."
else
    (crontab -l 2>/dev/null; echo "${CRON_LINE}") | crontab -
    echo "Cron job installed:"
    echo "  ${CRON_LINE}"
fi

echo ""
echo "George will now run automatically at 8:00 AM every day."
echo "Logs: ${LOG_FILE}"
echo ""
echo "To verify: crontab -l"
echo "To remove: crontab -l | grep -v 'george/main.py' | crontab -"
