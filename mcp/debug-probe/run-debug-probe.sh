#!/bin/bash
# debug-probe-mcp launcher
# Connects to persistent OpenOCD telnet on localhost:4444
# OpenOCD must be running separately:
#   openocd -f debugprobe/scripts/openocd/neorv32.cfg -c "telnet_port 4444" -c "gdb_port 3333"

export OPENOCD_TELNET_HOST=localhost
export OPENOCD_TELNET_PORT=4444
exec python3 /mnt/data-1tb/ai-design-studio/mcp/debug-probe/server.py