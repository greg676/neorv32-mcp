# PicoDualProbe JTAG Debug Commands — Integration Plan

**Date:** 2026-06-29
**Author:** Copilot (for Claw)

---

## What We Have

The PicoDualProbe (CMSIS-DAP on RP2040-Zero) is validated for JTAG access to the NeoRV32:
- IDCODE 0x00000001 detected
- RISC-V core: XLEN=32, misa=0x40801100 (RV32I + Zicsr + Zifencei)
- Halt works: PC=0xffe0013c (boot ROM)
- GDB server on port 3333

OpenOCD connects via CMSIS-DAPv2, JTAG at 1MHz, serial 50443405A87B281C.

## The 6 Minimum JTAG Debug Commands

| Command | OpenOCD telnet | What it does |
|---------|---------------|-------------|
| `dbg.halt` | `halt` | Halt the CPU. Stop execution. |
| `dbg.resume` | `resume` | Resume execution from current PC. |
| `dbg.read_reg` | `reg <name>` | Read one CPU register (pc, sp, ra, etc.) |
| `dbg.read_mem` | `mdw <addr> <count>` | Read memory (word-aligned, 32-bit) |
| `dbg.write_mem` | `mww <addr> <value>` | Write one word to memory |
| `dbg.status` | `poll` + `reg pc` | Is CPU halted or running? What's PC? |

That's the minimum set. Everything else (step, breakpoints, flash via probe) builds on these.

## How to Add Them to the MCP Server

### Architecture

```
MCP Server (server.py)
├── UART tools (existing 9 tools)
└── Probe tools (new, 6 tools)
    ├── Open OpenOCD telnet connection (localhost:4444)
    ├── Send command, read response
    └── Close connection (or keep persistent)
```

### OpenOCD as a Backend Process

OpenOCD runs as a persistent process with a telnet command interface on port 4444. The MCP server connects to it, sends commands, reads responses.

```
openocd -f picodualprobe-jtag.cfg -f neorv32.cfg
  -c "telnet_port 4444"
  -c "gdb_port 3333"
  → runs in background, listens on 4444
```

The MCP server opens a TCP socket to `localhost:4444`, sends commands like `halt\n`, reads the response.

### Implementation (tight, no spaghetti)

Add a `Probe` class to `server.py`:

```python
class Probe:
    """OpenOCD telnet interface for JTAG debug commands."""
    def __init__(self):
        self._sock = None
        self._host = "localhost"
        self._port = 4444
        self._enabled = False  # from profile: probe_mode

    def is_available(self):
        """Check if OpenOCD is running and probe is connected."""
        # Try to connect to telnet port
        # Return True/False

    def connect(self):
        """Connect to OpenOCD telnet (localhost:4444)."""
        # socket.create_connection((host, port), timeout=2)

    def send(self, cmd):
        """Send a command, read until prompt (> )."""
        # sock.sendall(cmd + "\n")
        # read until "> " prompt
        # return text

    def halt(self):
        return self.send("halt")

    def resume(self):
        return self.send("resume")

    def read_reg(self, name):
        return self.send(f"reg {name}")

    def read_mem(self, addr, count=1):
        return self.send(f"mdw 0x{addr} {count}")

    def write_mem(self, addr, value):
        return self.send(f"mww 0x{addr} 0x{value}")

    def status(self):
        r = self.send("poll")
        pc = self.send("reg pc")
        return {"poll": r, "pc": pc}
```

### Tool Functions

```python
_probe = Probe()

def dbg_halt() -> dict:
    """Halt the CPU via JTAG probe."""
    if not _probe.is_available():
        return {"error": "Probe not available (OpenOCD not running?)"}
    return {"result": _probe.halt()}

def dbg_resume() -> dict:
    """Resume CPU execution via JTAG probe."""
    if not _probe.is_available():
        return {"error": "Probe not available"}
    return {"result": _probe.resume()}

def dbg_read_reg(name: str) -> dict:
    """Read a CPU register (pc, sp, ra, a0-a7, etc.)."""
    return {"register": name, "value": _probe.read_reg(name)}

def dbg_read_mem(address: str, count: int = 1) -> dict:
    """Read memory words (32-bit aligned)."""
    return {"address": address, "count": count, "data": _probe.read_mem(address, count)}

def dbg_write_mem(address: str, value: str) -> dict:
    """Write one word to memory."""
    return {"address": address, "written": value, "result": _probe.write_mem(address, value)}

def dbg_status() -> dict:
    """Probe status: is CPU halted? What's PC?"""
    return _probe.status()
```

### Tool Registry (add 6 tools)

```python
PARAM_ADDR = {"address": {"type": "string", "description": "Hex address (e.g. '80000000')"}}
PARAM_REG = {"name": {"type": "string", "description": "Register name (pc, sp, ra, etc.)"}}

TOOLS = {
    # ... existing 9 UART tools ...
    "dbg.halt":       {"fn": dbg_halt,       "desc": "Halt CPU via JTAG probe", "schema": {}},
    "dbg.resume":     {"fn": dbg_resume,     "desc": "Resume CPU execution via JTAG probe", "schema": {}},
    "dbg.read_reg":   {"fn": dbg_read_reg,   "desc": "Read CPU register (pc, sp, ra, etc.)", "schema": {"type": "object", "properties": {**PARAM_REG}, "required": ["name"]}},
    "dbg.read_mem":   {"fn": dbg_read_mem,   "desc": "Read memory words (32-bit)", "schema": {"type": "object", "properties": {**PARAM_ADDR, "count": {"type": "integer", "default": 1}}, "required": ["address"]}},
    "dbg.write_mem":  {"fn": dbg_write_mem,  "desc": "Write one word to memory", "schema": {"type": "object", "properties": {**PARAM_ADDR, "value": {"type": "string", "description": "Hex value (e.g. '00000001')"}}, "required": ["address", "value"]}},
    "dbg.status":     {"fn": dbg_status,     "desc": "Probe status: halted/running + PC", "schema": {}},
}
```

### Profile Config

Add to `neorv_basic_plus.json`:

```json
{
  "probe": {
    "mode": "cmsis",
    "openocd_config": "/mnt/data-1tb/ai-design-studio/debugprobe/scripts/openocd/neorv32.cfg",
    "telnet_port": 4444,
    "gdb_port": 3333,
    "serial": "50443405A87B281C"
  }
}
```

When `mode` is `"off"`, probe tools return "Probe not available". When `"cmsis"`, the server expects OpenOCD running on the telnet port.

### OpenOCD Startup

The MCP server does NOT start OpenOCD — that's a separate process (could be a systemd service or a launch script). The server just connects to its telnet port. This keeps it simple:

```bash
# Start OpenOCD (manual or systemd)
openocd -f scripts/openocd/neorv32.cfg -c "telnet_port 4444" -c "gdb_port 3333"
```

Or add to `run-hardware-mcp.sh`:
```bash
# Start OpenOCD if probe is enabled
if [ "$ADS_HW_PROBE" = "cmsis" ]; then
  openocd -f .../neorv32.cfg -c "telnet_port 4444" -c "gdb_port 3333" &
  sleep 1
fi
exec python3 server.py
```

### What hw.status Would Show with Probe

```json
{
  "command": "hw.status",
  "device_state": "FIRMWARE",
  "probe": {
    "mode": "cmsis",
    "connected": true,
    "cpu_halted": false,
    "pc": "0x000004a2"
  },
  "sys": [...],
  "id": [...]
}
```

If probe is connected, `hw.status` reads PC via JTAG and includes it. If not, it skips probe info and uses UART only.

### Safety

- `dbg.write_mem` is the only dangerous probe command. It writes to memory directly.
- No safety gate needed for read commands (halt, read_reg, read_mem, status are all safe).
- `dbg.write_mem` should probably require the same pattern as `hw.flash_elf` — but for now, it's a debug tool. The LLM description will say "writes directly to memory — use with caution."

### What This Enables

1. **Ground truth at startup** — probe reads PC, knows if CPU is in bootloader or firmware
2. **Load .elf via OpenOCD** — no bootloader needed (future: `dbg.load_elf`)
3. **Reset if locked** — `dbg.halt` + `dbg.resume` can unstick a crashed CPU
4. **Memory inspection** — read codec registers, GPIO state, DMA status directly from memory-mapped addresses
5. **Debug running code** — halt, step, inspect, resume without UART

### Total Tool Count

9 UART tools + 6 probe tools = **15 tools**

### What's NOT Included (future)

- `dbg.step` — single-step (easy to add: `step` command)
- `dbg.breakpoint` — set/remove breakpoints
- `dbg.load_elf` — load via OpenOCD instead of bootloader
- `dbg.reset` — hardware reset via probe
- `dbg.flash` — flash via OpenOCD instead of bootloader

These can be added later one at a time as needed.