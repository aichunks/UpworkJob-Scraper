#!/bin/bash
# Kill the running app (systemd service and/or any stray processes) and start a fresh one.
# Use after changing code so the updated version is picked up.

SERVICE="upwork.service"
PROJECT_DIR="/media/parmpal/Data/Codes/VibeCoding/UpworkJobScrapper"

echo "==> Stopping $SERVICE"
systemctl --user stop "$SERVICE" 2>/dev/null

# Kill anything still holding the app open (manual runs, orphaned reload workers).
echo "==> Killing stray run.py / uvicorn processes"
pkill -f "$PROJECT_DIR/run.py"
pkill -f "app.main:app"

# Give the port time to be released.
for _ in $(seq 1 20); do
  pgrep -f "$PROJECT_DIR/run.py" >/dev/null || break
  sleep 0.5
done

# Anything that ignored SIGTERM gets SIGKILL.
pkill -9 -f "$PROJECT_DIR/run.py" 2>/dev/null
pkill -9 -f "app.main:app" 2>/dev/null

echo "==> Starting $SERVICE"
systemctl --user start "$SERVICE"
sleep 2
systemctl --user --no-pager status "$SERVICE" | head -n 15
