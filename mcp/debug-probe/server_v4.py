#!/usr/bin/env python3
"""
debug-probe-mcp — JTAG debug commands via persistent OpenOCD telnet.

Architecture:
  OpenOCD runs as a daemon (telnet on 4444, gdb on 3333).
  This server connects to telnet, sends commands, returns responses.
  OpenOCD never exits — the USB endpoint stays alive.

Tools:
  dbg.status    — is CPU halted? what's PC?
  dbg.halt      — halt the CPU
  dbg.resume     — resume execution
  dbg.read_reg  — read a CPU register (pc, sp, ra, etc.)
  dbg.read_mem  — read memory words (32-bit)
  dbg.write_mem — write one word to memory
"""

import json
import os
import sys
import time
import socket
from pathlib import Path
from datetime import datetime, timezone

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

OPENOCD_HOST = os.environ.get("OPENOCD_TELNET_HOST", "localhost")
OPENOCD_PORT = int(os.environ.get("OPENOCD_TELNET_PORT", "4444"))

# ---------------------------------------------------------------------------
# OpenOCD telnet client
# ---------------------------------------------------------------------------

class OpenOCDTelnet:
    def __init__(self):
        self._sock = None

    def is_available(self):
        """Check if OpenOCD telnet is reachable."""
        try:
            s = socket.create_connection((OPENOCD_HOST, OPENOCD_PORT), timeout=2)
            s.close()
            return True
        except Exception:
            return False

    def connect(self):
        """Connect once and keep the connection open."""
        if self._sock is not None:
            return True
        self._sock = socket.create_connection((OPENOCD_HOST, OPENOCD_PORT), timeout=3)
        self._sock.settimeout(3.0)
        # Read and discard banner
        time.sleep(0.5)
        try:
            self._sock.recv(4096)
        except socket.timeout:
            pass
        return True

    def disconnect(self):
        if self._sock:
            try:
                self._sock.close()
            except Exception:
                pass
        self._sock = None

    def send(self, cmd):
        """Send a command on the persistent connection, return clean response."""
        if self._sock is None:
            self.connect()
        # Small delay to let any previous response drain
        time.sleep(0.1)
        # Flush any leftover data
        self._sock.setblocking(False)
        try:
            while True:
                data = self._sock.recv(4096)
                if not data:
                    break
        except (BlockingIOError, ConnectionResetError):
            pass
        self._sock.setblocking(True)
        self._sock.settimeout(5.0)
        # Send command
        self._sock.sendall((cmd + "\n").encode())
        # Read until we see the prompt "> " at the end
        buf = b""
        deadline = time.time() + 5.0
        while time.time() < deadline:
            try:
                chunk = self._sock.recv(4096)
                if not chunk:
                    break
                buf += chunk
                # OpenOCD ends responses with "> " (sometimes with trailing \r\n)
                stripped = buf.rstrip()
                if stripped.endswith(b">") or stripped.endswith(b"> "):
                    break
            except socket.timeout:
                break
        text = buf.decode("utf-8", errors="replace")
        # Clean up: remove control chars, command echo, prompts, info lines
        lines = text.splitlines()
        clean = []
        for line in lines:
            s = line.strip()
            if not s:
                continue
            if s == cmd.strip():
                continue
            if s in (">", "> "):
                continue
            if s.startswith("Info :"):
                continue
            if s.startswith("accepting 'telnet'"):
                continue
            # Remove backspace chars and null bytes
            s = s.replace("\b", "").replace("\x00", "")
            if s:
                clean.append(s)
        return "\n".join(clean).strip()

_ocd = OpenOCDTelnet()

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def audit(tool, result, duration_ms=0):
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "server": "debug-probe-mcp",
        "tool": tool,
        "result": result,
        "duration_ms": round(duration_ms, 1),
    }
    log_dir = Path("/mnt/data-1tb/ai-design-studio/audit")
    log_dir.mkdir(parents=True, exist_ok=True)
    try:
        with open(log_dir / "audit.jsonl", "a") as f:
            f.write(json.dumps(entry) + "\n")
    except Exception:
        pass

def _check_probe():
    """Returns error dict if probe not available, None if OK."""
    if not _ocd.is_available():
        return {"error": "OpenOCD not running. Start it with: openocd -f neorv32.cfg -c 'telnet_port 4444'"}
    return None

# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

def dbg_status():
    """Probe status: halt, read PC + key registers, resume.
    Safe to call anytime — CPU is resumed after."""
    t0 = time.time()
    err = _check_probe()
    if err:
        audit("dbg.status", "error", (time.time() - t0) * 1000)
        return err
    _ocd.send("halt")
    poll = _ocd.send("poll")
    pc = _ocd.send("reg pc")
    sp = _ocd.send("reg sp")
    _ocd.send("resume")
    result = {
        "command": "dbg.status",
        "poll": poll,
        "pc": pc,
        "sp": sp,
        "note": "CPU was halted for read, then resumed.",
    }
    audit("dbg.status", "ok", (time.time() - t0) * 1000)
    return result

def dbg_halt():
    """Halt the CPU via JTAG."""
    t0 = time.time()
    err = _check_probe()
    if err:
        audit("dbg.halt", "error", (time.time() - t0) * 1000)
        return err
    result = {"command": "dbg.halt", "result": _ocd.send("halt")}
    audit("dbg.halt", "ok", (time.time() - t0) * 1000)
    return result

def dbg_resume():
    """Resume CPU execution."""
    t0 = time.time()
    err = _check_probe()
    if err:
        audit("dbg.resume", "error", (time.time() - t0) * 1000)
        return err
    result = {"command": "dbg.resume", "result": _ocd.send("resume")}
    audit("dbg.resume", "ok", (time.time() - t0) * 1000)
    return result

def dbg_read_reg(name: str):
    """Read a CPU register (pc, sp, ra, a0-a7, etc.)."""
    t0 = time.time()
    err = _check_probe()
    if err:
        audit("dbg.read_reg", "error", (time.time() - t0) * 1000)
        return err
    result = {
        "command": "dbg.read_reg",
        "register": name,
        "value": _ocd.send(f"reg {name}"),
    }
    audit("dbg.read_reg", "ok", (time.time() - t0) * 1000)
    return result

def dbg_read_mem(address: str, count: int = 1):
    """Read memory words (32-bit aligned)."""
    t0 = time.time()
    err = _check_probe()
    if err:
        audit("dbg.read_mem", "error", (time.time() - t0) * 1000)
        return err
    result = {
        "command": "dbg.read_mem",
        "address": address,
        "count": count,
        "data": _ocd.send(f"mdw 0x{address} {count}"),
    }
    audit("dbg.read_mem", "ok", (time.time() - t0) * 1000)
    return result

def dbg_write_mem(address: str, value: str):
    """Write one word to memory. Use with caution."""
    t0 = time.time()
    err = _check_probe()
    if err:
        audit("dbg.write_mem", "error", (time.time() - t0) * 1000)
        return err
    result = {
        "command": "dbg.write_mem",
        "address": address,
        "written": value,
        "result": _ocd.send(f"mww 0x{address} 0x{value}"),
    }
    audit("dbg.write_mem", "ok", (time.time() - t0) * 1000)
    return result

def dbg_step():
    """Single-step one instruction. CPU must be halted first."""
    t0 = time.time()
    err = _check_probe()
    if err:
        audit("dbg.step", "error", (time.time() - t0) * 1000)
        return err
    result = {"command": "dbg.step", "result": _ocd.send("step")}
    audit("dbg.step", "ok", (time.time() - t0) * 1000)
    return result

def dbg_write_reg(name: str, value: str):
    """Write a CPU register. CPU must be halted first."""
    t0 = time.time()
    err = _check_probe()
    if err:
        audit("dbg.write_reg", "error", (time.time() - t0) * 1000)
        return err
    result = {
        "command": "dbg.write_reg",
        "register": name,
        "value": value,
        "result": _ocd.send(f"reg {name} 0x{value}"),
    }
    audit("dbg.write_reg", "ok", (time.time() - t0) * 1000)
    return result

def dbg_reset():
    """Reset the CPU via JTAG. Board restarts from boot vector."""
    t0 = time.time()
    err = _check_probe()
    if err:
        audit("dbg.reset", "error", (time.time() - t0) * 1000)
        return err
    result = {"command": "dbg.reset", "result": _ocd.send("reset")}
    audit("dbg.reset", "ok", (time.time() - t0) * 1000)
    return result

def dbg_disasm(address: str, count: int = 4):
    """Disassemble instructions at address. CPU must be halted."""
    t0 = time.time()
    err = _check_probe()
    if err:
        audit("dbg.disasm", "error", (time.time() - t0) * 1000)
        return err
    result = {
        "command": "dbg.disasm",
        "address": address,
        "count": count,
        "disassembly": _ocd.send(f"disasm 0x{address} {count}"),
    }
    audit("dbg.disasm", "ok", (time.time() - t0) * 1000)
    return result

def dbg_breakpoint(address: str, length: int = 0):
    """Set a breakpoint at address. CPU must be halted."""
    t0 = time.time()
    err = _check_probe()
    if err:
        audit("dbg.breakpoint", "error", (time.time() - t0) * 1000)
        return err
    result = {
        "command": "dbg.breakpoint",
        "address": address,
        "result": _ocd.send(f"bp 0x{address} {length}"),
    }
    audit("dbg.breakpoint", "ok", (time.time() - t0) * 1000)
    return result

def dbg_remove_breakpoint(address: str):
    """Remove a breakpoint at address."""
    t0 = time.time()
    err = _check_probe()
    if err:
        audit("dbg.remove_breakpoint", "error", (time.time() - t0) * 1000)
        return err
    result = {
        "command": "dbg.remove_breakpoint",
        "address": address,
        "result": _ocd.send(f"rbp 0x{address}"),
    }
    audit("dbg.remove_breakpoint", "ok", (time.time() - t0) * 1000)
    return result

def dbg_read_mem_block(address: str, size: str = "word", count: int = 16):
    """Read memory block. size: 'byte', 'halfword', or 'word'. CPU must be halted."""
    t0 = time.time()
    err = _check_probe()
    if err:
        audit("dbg.read_mem_block", "error", (time.time() - t0) * 1000)
        return err
    cmd_map = {"byte": "mdb", "halfword": "mdh", "word": "mdw"}
    ocd_cmd = cmd_map.get(size, "mdw")
    result = {
        "command": "dbg.read_mem_block",
        "address": address,
        "size": size,
        "count": count,
        "data": _ocd.send(f"{ocd_cmd} 0x{address} {count}"),
    }
    audit("dbg.read_mem_block", "ok", (time.time() - t0) * 1000)
    return result

def dbg_write_mem_block(address: str, data: str, size: str = "word"):
    """Write memory block. data: space-separated hex values. size: 'byte', 'halfword', 'word'. CPU must be halted."""
    t0 = time.time()
    err = _check_probe()
    if err:
        audit("dbg.write_mem_block", "error", (time.time() - t0) * 1000)
        return err
    cmd_map = {"byte": "mwb", "halfword": "mwh", "word": "mww"}
    ocd_cmd = cmd_map.get(size, "mww")
    result = {
        "command": "dbg.write_mem_block",
        "address": address,
        "size": size,
        "data": data,
        "result": _ocd.send(f"{ocd_cmd} 0x{address} {data}"),
    }
    audit("dbg.write_mem_block", "ok", (time.time() - t0) * 1000)
    return result

def dbg_list_breakpoints():
    """List all active breakpoints."""
    t0 = time.time()
    err = _check_probe()
    if err:
        audit("dbg.list_breakpoints", "error", (time.time() - t0) * 1000)
        return err
    result = {
        "command": "dbg.list_breakpoints",
        "breakpoints": _ocd.send("bp list"),
    }
    audit("dbg.list_breakpoints", "ok", (time.time() - t0) * 1000)
    return result

def dbg_halt_status():
    """Check if CPU is halteded without halting. Returns poll status."""
    t0 = time.time()
    err = _check_probe()
    if err:
        audit("dbg.halt_status", "error", (time.time() - t0) * 1000)
        return err
    result = {
        "command": "dbg.halt_status",
        "poll": _ocd.send("poll"),
    }
    audit("dbg.halt_status", "ok", (time.time() - t0) * 1000)
    return result

# ---------------------------------------------------------------------------
# Tool registry
# ---------------------------------------------------------------------------

PARAM_REG = {"name": {"type": "string", "description": "Register name (pc, sp, ra, a0-a7, etc.)"}}
PARAM_REG_VAL = {"value": {"type": "string", "description": "Hex value without 0x (e.g. '00000001')"}}
PARAM_ADDR = {"address": {"type": "string", "description": "Hex address without 0x (e.g. '80000000')"}}
PARAM_VAL = {"value": {"type": "string", "description": "Hex value without 0x (e.g. '00000001')"}}
PARAM_SIZE = {"size": {"type": "string", "description": "Data size: 'byte', 'halfword', or 'word' (default)", "default": "word"}}
PARAM_DATA = {"data": {"type": "string", "description": "Space-separated hex values (e.g. '00000001 00000002')"}}

TOOLS = {
    "dbg.status":           {"fn": dbg_status,           "desc": "Halt CPU, read PC+SP, resume. Safe snapshot of CPU state.", "schema": {}},
    "dbg.halt":             {"fn": dbg_halt,             "desc": "Halt the CPU via JTAG probe", "schema": {}},
    "dbg.resume":            {"fn": dbg_resume,           "desc": "Resume CPU execution via JTAG probe", "schema": {}},
    "dbg.halt_status":      {"fn": dbg_halt_status,      "desc": "Check if CPU is halted without halting (read-only poll)", "schema": {}},
    "dbg.step":             {"fn": dbg_step,             "desc": "Single-step one instruction (CPU must be halted)", "schema": {}},
    "dbg.read_reg":         {"fn": dbg_read_reg,         "desc": "Read a CPU register (pc, sp, ra, a0-a7, etc.)", "schema": {"type": "object", "properties": {**PARAM_REG}, "required": ["name"]}},
    "dbg.write_reg":        {"fn": dbg_write_reg,        "desc": "Write a CPU register (CPU must be halted)", "schema": {"type": "object", "properties": {**PARAM_REG, **PARAM_REG_VAL}, "required": ["name", "value"]}},
    "dbg.read_mem":         {"fn": dbg_read_mem,         "desc": "Read memory words (32-bit aligned)", "schema": {"type": "object", "properties": {**PARAM_ADDR, "count": {"type": "integer", "default": 1}}, "required": ["address"]}},
    "dbg.write_mem":        {"fn": dbg_write_mem,        "desc": "Write one word to memory (use with caution)", "schema": {"type": "object", "properties": {**PARAM_ADDR, **PARAM_VAL}, "required": ["address", "value"]}},
    "dbg.read_mem_block":   {"fn": dbg_read_mem_block,   "desc": "Read memory block (byte/halfword/word). CPU must be halted.", "schema": {"type": "object", "properties": {**PARAM_ADDR, **PARAM_SIZE, "count": {"type": "integer", "default": 16}}, "required": ["address"]}},
    "dbg.write_mem_block":  {"fn": dbg_write_mem_block,  "desc": "Write memory block (byte/halfword/word). CPU must be halted.", "schema": {"type": "object", "properties": {**PARAM_ADDR, **PARAM_DATA, **PARAM_SIZE}, "required": ["address", "data"]}},
    "dbg.reset":            {"fn": dbg_reset,            "desc": "Reset the CPU via JTAG (restarts from boot vector)", "schema": {}},
    "dbg.disasm":           {"fn": dbg_disasm,           "desc": "Disassemble instructions at address (CPU must be halted)", "schema": {"type": "object", "properties": {**PARAM_ADDR, "count": {"type": "integer", "default": 4}}, "required": ["address"]}},
    "dbg.breakpoint":       {"fn": dbg_breakpoint,       "desc": "Set a breakpoint at address (CPU must be halted)", "schema": {"type": "object", "properties": {**PARAM_ADDR, "length": {"type": "integer", "default": 0}}, "required": ["address"]}},
    "dbg.remove_breakpoint": {"fn": dbg_remove_breakpoint, "desc": "Remove a breakpoint at address", "schema": {"type": "object", "properties": {**PARAM_ADDR}, "required": ["address"]}},
    "dbg.list_breakpoints":  {"fn": dbg_list_breakpoints,  "desc": "List all active breakpoints", "schema": {}},
}

# ---------------------------------------------------------------------------
# MCP server
# ---------------------------------------------------------------------------

def main():
    import asyncio
    from mcp.server import Server
    from mcp.server.stdio import stdio_server
    from mcp.types import Tool, TextContent

    server = Server("debug-probe-mcp")

    @server.list_tools()
    async def list_tools():
        tools = []
        for name, info in TOOLS.items():
            schema = info.get("schema", {}) or {"type": "object", "properties": {}}
            if "type" not in schema:
                schema["type"] = "object"
            tools.append(Tool(name=name, description=info["desc"], inputSchema=schema))
        return tools

    @server.call_tool()
    async def call_tool(name: str, arguments: dict):
        if name not in TOOLS:
            return [TextContent(type="text", text=json.dumps({"error": f"Unknown tool: {name}"}))]
        try:
            result = TOOLS[name]["fn"](**arguments)
            return [TextContent(type="text", text=json.dumps(result, indent=2))]
        except Exception as e:
            return [TextContent(type="text", text=json.dumps({"error": str(e)}))]

    async def run():
        async with stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream, server.create_initialization_options())

    asyncio.run(run())

if __name__ == "__main__":
    main()