#!/usr/bin/env python3
"""
hardware-debug-mcp v3 — Minimal, robust hardware access via UART.

Design rules:
- One transport: stdio MCP.
- One hardware path: UART to the NeoRV32/Arty debug console.
- Internal state management: the server tracks bootloader/firmware state
  and auto-switches as needed. The user never calls "enter bootloader".
- Config is a simple JSON file (legacy profile or a dedicated v3 config).
- Every tool returns JSON. Every UART call has a hard timeout.

State machine:
  UNAVAILABLE → port not found or UART error
  BOOTLOADER  → NeoRV32 bootloader prompt (CMD:>)
  FIRMWARE    → our debug console running (NeoRV32 Debug Console)
  APPLICATION → user firmware running (no prompt response)

Bootloader protocol (critical):
  The NeoRV32 bootloader ALWAYS starts an auto-boot countdown (~8 sec)
  when entered — from power-on OR from firmware 'exit'. If not interrupted
  with \\r, it loads flash → RAM → executes firmware automatically.

  Getting INTO bootloader (proven method):
    - From firmware: send 'exit\\r' → wait 200ms → send '\\r' to abort countdown
    - From power-on: send '\\r' during the 8-sec countdown
    - If application crashed: bootloader catches it, returns to countdown,
      '\\r' still works to stay in bootloader
    - If truly locked (no UART response): hard reset or probe reset required

  Getting OUT of bootloader (to firmware):
    - 'l' — load from SPI flash into RAM (the firmware object)
    - 'e' — execute whatever is currently in RAM
    - (or just let the 8-sec countdown expire — auto loads + executes)

  Flash memory model:
    - SPI flash holds ONE object: the firmware (our debug console)
    - 'u' uploads a binary to RAM (temporary, gone on reset)
    - 's' writes whatever is currently in RAM to flash (permanent)
    - 'l' loads from flash to RAM
    - 'e' executes from RAM
    - Flash is only changed via: upload to RAM ('u') → write to flash ('s')

Auto-switching:
  hw.uart_terminal → if BOOTLOADER, send 'l' + 'e' to enter firmware first
  hw.load_elf      → _enter_bootloader() internally, upload to RAM, execute
  hw.flash_elf     → _enter_bootloader() internally, upload + flash, then
                     _ensure_firmware() to return to firmware
  hw.status        → probes state, reports it, does NOT switch
"""

import json
import os
import sys
import time
import hashlib
import re
from pathlib import Path
from datetime import datetime, timezone

import serial

# ---------------------------------------------------------------------------
# Config loading (lazy, safe)
# ---------------------------------------------------------------------------

CONFIG_PATH = os.environ.get(
    "ADS_HW_CONFIG",
    "/mnt/data-1tb/ai-design-studio/profiles/neorv_basic_plus.json",
)

_config = None

def get_config():
    global _config
    if _config is not None:
        return _config

    path = Path(CONFIG_PATH)
    if not path.exists():
        _config = {
            "uart": {"port": "/dev/ttyUSB0", "baud": 19200},
            "board": {"name": "unknown"},
            "codec": {"chip": "cs42448", "i2c_addr": "0x48"},
            "recovery_firmware": None,
        }
        return _config

    with open(path) as f:
        raw = json.load(f)

    # Accept both legacy profile shape and a flat v3 shape.
    uart = raw.get("uart")
    if uart is None:
        cpu = raw.get("hardware", {}).get("cpu_domain", {})
        for iface in cpu.get("console_interfaces", []):
            if iface.get("type") == "ftdi_uart":
                uart = {"port": iface.get("port", "/dev/ttyUSB0"),
                        "baud": iface.get("baud", 19200)}
                break
        if uart is None:
            uart = {"port": "/dev/ttyUSB0", "baud": 19200}

    board_name = raw.get("hardware", {}).get("board", {}).get("name", "unknown")
    codec = raw.get("codec", {"chip": "cs42448", "i2c_addr": "0x48"})
    recovery_firmware = raw.get("recovery_firmware")

    _config = {
        "uart": uart,
        "board": {"name": board_name},
        "codec": codec,
        "recovery_firmware": recovery_firmware,
    }
    return _config

# ---------------------------------------------------------------------------
# UART wrapper
# ---------------------------------------------------------------------------

class UART:
    def __init__(self):
        self._ser = None
        self._cfg = get_config()["uart"]
        self._actual_port = None  # the port we actually found

    @property
    def port(self):
        return self._actual_port or self._cfg.get("port", "/dev/ttyUSB0")

    @property
    def baud(self):
        return int(self._cfg.get("baud", 19200))

    def is_open(self):
        return self._ser is not None and self._ser.is_open

    def _try_port(self, portname):
        """Try to open a port and check for firmware/bootloader prompt.
        Hard timeout — never blocks."""
        try:
            s = serial.Serial(portname, self.baud, timeout=0.5)
            s.reset_input_buffer()
            s.write(b"\r")
            # Read with 1s hard deadline
            deadline = time.time() + 1.0
            buf = b""
            while time.time() < deadline:
                if s.in_waiting:
                    buf += s.read(s.in_waiting)
                else:
                    time.sleep(0.05)
            s.close()
            data = buf.decode("utf-8", errors="replace")
            if "cmd:>" in data.lower() or ">" in data or "debug console" in data.lower():
                return True
        except Exception:
            return False
        return False

    def _auto_find_port(self):
        """Scan all ttyUSB ports for the board. Returns port name or None."""
        import glob
        ports = sorted(glob.glob("/dev/ttyUSB*"))
        # Try configured port first
        configured = self._cfg.get("port", "/dev/ttyUSB0")
        if configured in ports:
            ports.remove(configured)
            ports.insert(0, configured)
        for p in ports:
            if self._try_port(p):
                return p
        return None

    def connect(self):
        if self.is_open():
            return True
        port = self._cfg.get("port", "/dev/ttyUSB0")
        try:
            self._ser = serial.Serial(port, self.baud, timeout=2.0)
            self._ser.reset_input_buffer()
            self._ser.reset_output_buffer()
            self._actual_port = port
            return True
        except Exception:
            pass
        # Port busy or failed — release and retry
        self.disconnect()
        time.sleep(0.2)
        try:
            self._ser = serial.Serial(port, self.baud, timeout=2.0)
            self._ser.reset_input_buffer()
            self._ser.reset_output_buffer()
            self._actual_port = port
            return True
        except Exception as e:
            self._ser = None
            raise RuntimeError(f"Cannot open UART {port}: {e}")

    def disconnect(self):
        if self._ser and self._ser.is_open:
            try:
                self._ser.close()
            except Exception:
                pass
        self._ser = None

    def send(self, data: bytes):
        if not self.is_open():
            self.connect()
        self._ser.write(data)
        self._ser.flush()

    def read_until_deadline(self, deadline: float) -> bytes:
        """Read all available bytes until deadline."""
        buf = b""
        while time.time() < deadline:
            if self._ser.in_waiting:
                chunk = self._ser.read(self._ser.in_waiting)
                if chunk:
                    buf += chunk
            else:
                time.sleep(0.02)
        return buf

    def send_and_read(self, data: bytes, timeout: float = 2.0) -> dict:
        """Send raw bytes, read response with hard timeout."""
        if not self.is_open():
            try:
                self.connect()
            except RuntimeError as e:
                return {"error": str(e)}

        try:
            self._ser.reset_input_buffer()
            self.send(data)
            deadline = time.time() + timeout
            buf = self.read_until_deadline(deadline)
            text = buf.decode("utf-8", errors="replace")
            lines = [l.strip() for l in text.splitlines() if l.strip()]
            return {
                "raw": text,
                "response": lines,
                "bytes": len(buf),
            }
        except Exception as e:
            return {"error": str(e)}

    def send_command(self, cmd: str, timeout: float = 2.0) -> dict:
        """Send a command string. Bootloader single-char commands get no CR."""
        if len(cmd) == 1:
            return self.send_and_read(cmd.encode("utf-8"), timeout=timeout)
        return self.send_and_read((cmd + "\r").encode("utf-8"), timeout=timeout)

_uart = UART()

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def audit(tool: str, result: str, duration_ms: float = 0):
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "server": "hardware-debug-v3",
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

_verified_ram_hash = None
_device_state = "UNKNOWN"  # UNKNOWN → UNAVAILABLE | BOOTLOADER | FIRMWARE | APPLICATION

# ---------------------------------------------------------------------------
# Internal state detection (not exposed as a tool)
# ---------------------------------------------------------------------------

def _probe_state() -> str:
    """Send \\r, check the TAIL of response for current prompt marker.
    Returns state string. Only the last line matters — earlier lines
    may be stale output from previous commands."""
    global _device_state

    if not os.path.exists(_uart.port):
        _device_state = "UNAVAILABLE"
        return _device_state

    r = _uart.send_and_read(b"\r", timeout=2.0)
    if "error" in r:
        _device_state = "UNAVAILABLE"
        return _device_state

    # Look at the tail — last non-empty line is the current prompt
    lines = [l.strip() for l in r.get("raw", "").splitlines() if l.strip()]
    tail = lines[-1].lower() if lines else ""

    if "cmd:>" in tail:
        _device_state = "BOOTLOADER"
    elif "debug console" in tail:
        _device_state = "FIRMWARE"
    elif tail.endswith(">") or tail.endswith("> "):
        _device_state = "FIRMWARE"
    else:
        _device_state = "APPLICATION"
    return _device_state

# ---------------------------------------------------------------------------
# Internal bootloader management (not exposed as a tool)
# ---------------------------------------------------------------------------

def _enter_bootloader() -> dict:
    """Get into bootloader and STAY there.
    Proven: exit\r → 200ms → \r (abort countdown) → verify CMD:>"""
    global _device_state
    t0 = time.time()
    result = {"command": "_enter_bootloader"}

    if not os.path.exists(_uart.port):
        _device_state = "UNAVAILABLE"
        result["error"] = f"UART port {_uart.port} not found"
        audit("_enter_bootloader", "error", (time.time() - t0) * 1000)
        return result

    # Flush any stale data in the buffer
    if _uart.is_open():
        _uart._ser.reset_input_buffer()

    # Probe: send \r, check the TAIL for current prompt
    r = _uart.send_and_read(b"\r", timeout=2.0)
    lines = [l.strip() for l in r.get("raw", "").splitlines() if l.strip()]
    tail = lines[-1].lower() if lines else ""

    if "cmd:>" in tail:
        _device_state = "BOOTLOADER"
        result["status"] = "already_in_bootloader"
        audit("_enter_bootloader", "ok", (time.time() - t0) * 1000)
        return result

    # Firmware running → exit\r → 200ms → \r to abort countdown
    _uart.send_command("exit", timeout=1.0)
    time.sleep(0.2)
    r = _uart.send_and_read(b"\r", timeout=2.0)

    # Verify CMD:> in the tail
    lines = [l.strip() for l in r.get("raw", "").splitlines() if l.strip()]
    tail = lines[-1].lower() if lines else ""
    if "cmd:>" in tail:
        _device_state = "BOOTLOADER"
        result["status"] = "entered_bootloader"
        audit("_enter_bootloader", "ok", (time.time() - t0) * 1000)
        return result

    # Fallback: send 'h' and check
    r = _uart.send_and_read(b"h", timeout=2.0)
    lines = [l.strip() for l in r.get("raw", "").splitlines() if l.strip()]
    tail = lines[-1].lower() if lines else ""
    if "cmd:>" in tail or "available cmds" in tail:
        _device_state = "BOOTLOADER"
        result["status"] = "entered_bootloader"
        audit("_enter_bootloader", "ok", (time.time() - t0) * 1000)
        return result

    result["status"] = "failed"
    result["error"] = "Could not reach bootloader — try hard reset"
    result["raw"] = r.get("raw", "")
    audit("_enter_bootloader", "error", (time.time() - t0) * 1000)
    return result

def _ensure_firmware() -> dict:
    """If in bootloader, load flash to RAM (l) then execute (e).
    Updates _device_state to FIRMWARE."""
    global _device_state
    t0 = time.time()
    result = {"command": "_ensure_firmware"}

    state = _probe_state()
    if state == "FIRMWARE":
        result["status"] = "already_in_firmware"
        audit("_ensure_firmware", "ok", (time.time() - t0) * 1000)
        return result

    if state == "BOOTLOADER":
        # Step 1: 'l' — load from SPI flash into RAM
        r_load = _uart.send_and_read(b"l", timeout=5.0)
        load_text = (r_load.get("raw", "") + " " + " ".join(r_load.get("response", []))).lower()
        result["load_response"] = r_load.get("response", [])

        if "error" in load_text:
            result["error"] = f"Flash load failed: {load_text}"
            audit("_ensure_firmware", "error", (time.time() - t0) * 1000)
            return result

        # Step 2: 'e' — execute what's now in RAM
        _uart.send_and_read(b"e", timeout=2.0)
        time.sleep(2.0)  # Give firmware time to boot

        # Read boot banner
        r = _uart.read_until_deadline(time.time() + 3.0)
        boot_text = r.decode("utf-8", errors="replace")
        if "debug console" in boot_text.lower() or "neorv32" in boot_text.lower():
            _device_state = "FIRMWARE"
            result["status"] = "entered_firmware"
            result["boot_banner"] = boot_text.strip()
            audit("_ensure_firmware", "ok", (time.time() - t0) * 1000)
            return result
        # Check again
        state = _probe_state()
        if state == "FIRMWARE":
            result["status"] = "entered_firmware"
            audit("_ensure_firmware", "ok", (time.time() - t0) * 1000)
            return result
        result["error"] = "Firmware did not start after 'l' + 'e'"
        result["raw"] = boot_text
        audit("_ensure_firmware", "error", (time.time() - t0) * 1000)
        return result

    result["error"] = f"Cannot ensure firmware from state {state}"
    audit("_ensure_firmware", "error", (time.time() - t0) * 1000)
    return result

# ---------------------------------------------------------------------------
# ELF load / flash
# ---------------------------------------------------------------------------

def load_elf(binary_path: str) -> dict:
    """Upload .elf/.bin to RAM via bootloader and execute."""
    global _verified_ram_hash
    t0 = time.time()
    result = {"command": "hw.load_elf", "binary": binary_path}

    if not os.path.exists(binary_path):
        result["error"] = f"File not found: {binary_path}"
        audit("hw.load_elf", "error", (time.time() - t0) * 1000)
        return result

    with open(binary_path, "rb") as f:
        binary_data = f.read()
    result["file_size"] = len(binary_data)

    bl = _enter_bootloader()
    if "error" in bl:
        result["error"] = f"Cannot reach bootloader: {bl['error']}"
        result["success"] = False
        audit("hw.load_elf", "error", (time.time() - t0) * 1000)
        return result

    # Send 'u' for upload.
    _uart.send_and_read(b"u", timeout=2.0)

    # Send binary raw — at 19200 baud, 128KB takes ~67 seconds
    _uart.send(binary_data)
    # Wait for upload to complete (up to 90 seconds at 19200 baud)
    r = _uart.read_until_deadline(time.time() + 90.0)
    upload_text = r.decode("utf-8", errors="replace").lower()
    result["upload_response"] = upload_text

    if "error" in upload_text:
        result["error"] = "Upload rejected by bootloader"
        result["success"] = False
        audit("hw.load_elf", "error", (time.time() - t0) * 1000)
        return result

    # Execute.
    _uart.send_and_read(b"e", timeout=2.0)
    _device_state = "APPLICATION"

    file_hash = hashlib.sha256(binary_data).hexdigest()
    _verified_ram_hash = file_hash

    result["success"] = True
    result["state"] = "APPLICATION"
    result["sha256"] = file_hash
    result["flash_ready"] = True
    audit("hw.load_elf", "ok", (time.time() - t0) * 1000)
    return result

def flash_elf(binary_path: str) -> dict:
    """Flash a previously-verified binary to SPI flash."""
    global _verified_ram_hash
    t0 = time.time()
    result = {"command": "hw.flash_elf", "binary": binary_path}

    if not os.path.exists(binary_path):
        result["error"] = f"File not found: {binary_path}"
        audit("hw.flash_elf", "error", (time.time() - t0) * 1000)
        return result

    with open(binary_path, "rb") as f:
        binary_data = f.read()
    file_hash = hashlib.sha256(binary_data).hexdigest()
    result["sha256"] = file_hash

    if _verified_ram_hash != file_hash:
        result["error"] = (
            "BLOCKED: binary was not loaded to RAM and verified first. "
            "Run hw.load_elf with this exact file, verify it works, then call hw.flash_elf."
        )
        result["success"] = False
        audit("hw.flash_elf", "blocked", (time.time() - t0) * 1000)
        return result

    bl = _enter_bootloader()
    if "error" in bl:
        result["error"] = f"Cannot reach bootloader: {bl['error']}"
        result["success"] = False
        audit("hw.flash_elf", "error", (time.time() - t0) * 1000)
        return result

    _uart.send_and_read(b"u", timeout=2.0)
    _uart.send(binary_data)
    time.sleep(1.0)
    _uart.read_until_deadline(time.time() + 5.0)

    # 's' writes whatever is currently in RAM to flash
    _uart.send_and_read(b"s", timeout=3.0)
    _uart.send_and_read(b"y", timeout=10.0)  # confirm

    r = _uart.read_until_deadline(time.time() + 10.0)
    flash_text = r.decode("utf-8", errors="replace")
    result["flash_response"] = flash_text
    result["success"] = "ok" in flash_text.lower() or "flashing" in flash_text.lower()
    result["info"] = "RAM contents written to SPI flash @0x00400000"

    # ALWAYS return to firmware after flashing
    fw = _ensure_firmware()
    result["return_to_firmware"] = fw.get("status", "unknown")
    audit("hw.flash_elf", "ok" if result["success"] else "error", (time.time() - t0) * 1000)
    return result

# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

def hw_status() -> dict:
    """Full interrogation: always round-trip firmware → bootloader → firmware.
    Grabs bootloader info (i) while in bootloader, then sys + id + help
    from firmware. Returns the complete picture from both sides."""
    t0 = time.time()
    cfg = get_config()
    port = cfg["uart"]["port"]
    result = {
        "command": "hw.status",
        "profile": CONFIG_PATH,
        "board": cfg["board"]["name"],
        "uart_port": port,
        "uart_port_exists": os.path.exists(port),
        "uart_connected": _uart.is_open(),
        "codec_chip": cfg["codec"].get("chip", "not_configured"),
        "codec_i2c_addr": cfg["codec"].get("i2c_addr", "not_configured"),
        "recovery_firmware": cfg.get("recovery_firmware"),
    }

    # Step 1: Probe initial state
    state = _probe_state()
    result["initial_state"] = state

    if state == "UNAVAILABLE":
        result["device_state"] = "UNAVAILABLE"
        result["error"] = f"UART port {port} not found or not responding"
        audit("hw.status", "error", (time.time() - t0) * 1000)
        return result

    # Step 2: Go to bootloader (mandatory — even if already in firmware)
    bl = _enter_bootloader()
    result["bootloader_entry"] = bl.get("status", "unknown")
    if "error" in bl:
        result["device_state"] = state
        result["error"] = f"Could not enter bootloader: {bl['error']}"
        audit("hw.status", "error", (time.time() - t0) * 1000)
        return result

    # Step 3: Grab bootloader info via 'i' (HWV, CLK, MISA, etc.)
    r_bl = _uart.send_and_read(b"i", timeout=2.0)
    if "error" not in r_bl:
        result["bootloader_info"] = r_bl.get("response", [])

    # Step 4: Return to firmware (l + e)
    fw = _ensure_firmware()
    result["firmware_entry"] = fw.get("status", "unknown")
    if "error" in fw:
        result["device_state"] = "BOOTLOADER"
        result["error"] = f"Could not return to firmware: {fw.get('error')}"
        audit("hw.status", "error", (time.time() - t0) * 1000)
        return result

    result["device_state"] = "FIRMWARE"

    # Step 5: Grab sys (clk, IMEM, DMEM, MISA)
    r_sys = _uart.send_command("sys", timeout=2.0)
    if "error" not in r_sys:
        result["sys"] = r_sys.get("response", [])

    # Step 6: Grab id (USERCODE, platform, fpga, bitstream, firmware version)
    r_id = _uart.send_command("id", timeout=2.0)
    if "error" not in r_id:
        result["id"] = r_id.get("response", [])

    # Step 7: Grab help (command list)
    r_help = _uart.send_command("help", timeout=2.0)
    if "error" not in r_help:
        result["firmware_commands"] = r_help.get("response", [])

    audit("hw.status", "ok", (time.time() - t0) * 1000)
    return result

def hw_uart_terminal(command: str) -> dict:
    """Send a command to the firmware debug console.
    If board is in bootloader, switches to firmware first (l + e).
    Returns the firmware response + what state we were in."""
    t0 = time.time()
    result = {"command": "hw.uart_terminal", "sent": command}

    # Check state — switch to firmware if needed
    state = _probe_state()
    result["was_state"] = state

    if state == "BOOTLOADER":
        switch = _ensure_firmware()
        result["switch_result"] = switch.get("status", "unknown")
        if "error" in switch:
            result["error"] = f"Cannot reach firmware: {switch.get('error')}"
            audit("hw.uart_terminal", "error", (time.time() - t0) * 1000)
            return result
        result["now_state"] = "FIRMWARE"
    elif state == "FIRMWARE":
        result["now_state"] = "FIRMWARE"
    else:
        result["now_state"] = state
        result["error"] = f"Cannot send command — device in {state} state"
        audit("hw.uart_terminal", "error", (time.time() - t0) * 1000)
        return result

    # Send the command
    r = _uart.send_command(command)
    result["response"] = r.get("response", [])
    result["raw"] = r.get("raw", "")
    if "error" in r:
        result["error"] = r["error"]
    audit("hw.uart_terminal", "ok" if "error" not in r else "error", (time.time() - t0) * 1000)
    return result

def hw_uart_debug(char: str = "\r") -> dict:
    """Send raw bytes, listen minimum 0.5s, keep reading until prompt returns.
    Reports timeout if it takes long, but still waits for '>' or 'CMD:>' to
    know the command completed. Returns everything received."""
    t0 = time.time()
    data = char.encode("utf-8") if char else b"\r"
    result = {"command": "hw.uart_debug", "sent": char}

    if not _uart.is_open():
        try:
            _uart.connect()
        except RuntimeError as e:
            result["error"] = str(e)
            audit("hw.uart_debug", "error", (time.time() - t0) * 1000)
            return result

    try:
        _uart._ser.reset_input_buffer()
        _uart.send(data)

        # Minimum 0.5s listen
        deadline = time.time() + 0.5
        buf = b""
        while time.time() < deadline:
            if _uart._ser.in_waiting:
                buf += _uart._ser.read(_uart._ser.in_waiting)
            else:
                time.sleep(0.02)

        # Keep reading until we see a prompt (up to 10s max)
        timeout_deadline = time.time() + 10.0
        timed_out = False
        while time.time() < timeout_deadline:
            text = buf.decode("utf-8", errors="replace")
            lines = [l.strip() for l in text.splitlines() if l.strip()]
            tail = lines[-1].lower() if lines else ""
            if tail.endswith(">") or tail.endswith("> ") or "cmd:>" in tail:
                break
            if _uart._ser.in_waiting:
                buf += _uart._ser.read(_uart._ser.in_waiting)
            else:
                time.sleep(0.02)
        else:
            timed_out = True

        text = buf.decode("utf-8", errors="replace")
        result["raw"] = text
        result["response"] = [l.strip() for l in text.splitlines() if l.strip()]
        result["bytes"] = len(buf)
        result["timed_out"] = timed_out
        if timed_out:
            result["warning"] = "No prompt seen within 10s — command may still be running"
    except Exception as e:
        result["error"] = str(e)

    audit("hw.uart_debug", "ok" if "error" not in result else "error", (time.time() - t0) * 1000)
    return result

def hw_release() -> dict:
    """Release the UART port so other processes or MCP users can access it.
    The server stays running — next tool call will auto-reconnect.
    Does NOT halt the CPU (use dbg.halt for that)."""
    t0 = time.time()
    _uart.disconnect()
    audit("hw.release", "ok", (time.time() - t0) * 1000)
    return {"status": "uart_released", "note": "UART port closed. Next tool call will auto-reconnect."}

def hw_help() -> dict:
    """Return a structured help guide for the LLM to understand the server."""
    t0 = time.time()
    result = {
        "command": "hw.help",
        "overview": (
            "This server controls a NeoRV32 RISC-V soft CPU on an Alchitry Pt V2 FPGA board. "
            "The board has two states: BOOTLOADER (flash programming) and FIRMWARE (debug console). "
            "The server manages state transitions automatically. Firmware is the idle/home state."
        ),
        "states": {
            "FIRMWARE": "Debug console running. Safe. This is where you want to be.",
            "BOOTLOADER": "NeoRV32 bootloader. Only for flashing. Auto-boot countdown runs on entry.",
            "APPLICATION": "User code running in RAM (after hw.load_elf). No debug console.",
            "UNAVAILABLE": "UART port not found or board not responding.",
        },
        "tools": {
            "hw.status": {
                "desc": "Full interrogation. Round-trips firmware → bootloader → firmware.",
                "returns": "initial_state, bootloader_info (HWV/CLK/MISA/SOC), sys (clk/mem/ISA), id (USERCODE/platform/fpga), firmware_commands",
                "use": "Call this first to understand the board state.",
            },
            "hw.uart_terminal": {
                "desc": "Send a command to the firmware debug console.",
                "args": "command (string, required)",
                "auto_switch": "If in bootloader, switches to firmware first (l+e).",
                "firmware_commands": {
                    "sys": "System status — clock, IMEM, DMEM, MISA",
                    "id": "Hardware identity — USERCODE, platform, FPGA, bitstream, firmware version",
                    "i2c scan": "Scan I2C bus for devices",
                    "codec status": "CS42448 codec status",
                    "codec regs": "Dump all codec registers",
                    "gpio status": "Read all GPIO pins",
                    "spi status": "SPI flash chip ID",
                    "exit": "Return to bootloader (server handles this internally)",
                    "help": "Print firmware command list",
                },
                "use": "Send 'codec status' to check the audio codec, 'i2c scan' to find devices, etc.",
            },
            "hw.uart_debug": {
                "desc": "Send raw bytes to UART. No state management, no auto-switching.",
                "args": "char (string, default \\r)",
                "behavior": "Listens 0.5s minimum, waits for prompt (up to 10s). Reports timed_out if no prompt.",
                "use": "Low-level escape hatch. For bootloader commands or debugging when hw.uart_terminal won't work.",
            },
            "hw.load_elf": {
                "desc": "Upload binary to RAM and execute. Temporary — gone on reset.",
                "args": "binary_path (string, required)",
                "flow": "enter bootloader → upload (u) → execute (e) → APPLICATION state",
                "safety": "Safe. If binary crashes, reset → bootloader → auto-loads firmware from flash.",
                "use": "Test new firmware without committing it to flash.",
            },
            "hw.flash_elf": {
                "desc": "Write a verified binary to SPI flash. Permanent.",
                "args": "binary_path (string, required)",
                "gate": "REQUIRES prior hw.load_elf of the SAME file (SHA-256 match). You must test in RAM first.",
                "flow": "enter bootloader → upload (u) → write to flash (s+y) → return to firmware (l+e)",
                "danger": "If you flash a broken binary, the board auto-loads it on every reset. Use hw.recover to fix.",
            },
            "hw.recover": {
                "desc": "Full recovery: flash the known-good recovery firmware and return to firmware.",
                "args": "none",
                "flow": "enter bootloader → upload recovery → write to flash → return to firmware",
                "use": "Call this after a bad flash bricks the board. Gets you back to working firmware.",
            },
            "hw.fw_file": {
                "desc": "Report or update the recovery firmware path.",
                "args": "path (string, optional) — if given, updates recovery firmware to this path",
                "returns": "path, exists, size, sha256 of the recovery firmware",
                "use": "Check what recovery firmware is set, or point it at a new build before recovering.",
            },
            "hw.release": {
                "desc": "Release the UART port. Server stays running, next call auto-reconnects.",
                "use": "Call this when done with UART tools so other users/processes can access the board. Does NOT halt the CPU.",
            },
        },
        "uart_sharing": {
            "rule": "The UART is a single port. Only one user at a time.",
            "protocol": "Call hw.release when finished. The next user's tool call will auto-reconnect.",
            "note": "hw.release does NOT stop the CPU. Use dbg.halt (debug-probe server) for that.",
        },
        "typical_workflow": [
            "1. hw.status — see what state the board is in",
            "2. hw.uart_terminal 'codec status' — check hardware peripherals",
            "3. hw.load_elf '/path/to/new.bin' — test new firmware in RAM",
            "4. hw.uart_terminal 'sys' — verify it works",
            "5. hw.flash_elf '/path/to/new.bin' — commit to flash (only after step 3+4 pass)",
            "6. If something breaks: hw.recover — restore known-good firmware",
            "7. hw.release — release UART when done so others can use it",
        ],
    }
    audit("hw.help", "ok", (time.time() - t0) * 1000)
    return result

# ---------------------------------------------------------------------------
# Recovery
# ---------------------------------------------------------------------------

def hw_recover() -> dict:
    """Full recovery: enter bootloader → upload recovery firmware → flash → return to firmware.
    Use after a bad flash bricks the board. Requires recovery_firmware in profile."""
    global _verified_ram_hash
    t0 = time.time()
    result = {"command": "hw.recover"}
    cfg = get_config()
    recovery_path = cfg.get("recovery_firmware")

    if not recovery_path:
        result["error"] = "No recovery_firmware path in profile config"
        audit("hw.recover", "error", (time.time() - t0) * 1000)
        return result

    if not os.path.exists(recovery_path):
        result["error"] = f"Recovery firmware not found: {recovery_path}"
        audit("hw.recover", "error", (time.time() - t0) * 1000)
        return result

    with open(recovery_path, "rb") as f:
        binary_data = f.read()
    result["recovery_firmware"] = recovery_path
    result["file_size"] = len(binary_data)
    file_hash = hashlib.sha256(binary_data).hexdigest()
    result["sha256"] = file_hash

    # Step 1: Enter bootloader
    bl = _enter_bootloader()
    if "error" in bl:
        result["error"] = f"Cannot reach bootloader: {bl['error']}"
        result["hint"] = "Try hard reset or probe reset, then call hw.recover again"
        audit("hw.recover", "error", (time.time() - t0) * 1000)
        return result
    result["bootloader"] = bl.get("status")

    # Step 2: Upload recovery firmware to RAM
    _uart.send_and_read(b"u", timeout=2.0)
    _uart.send(binary_data)
    time.sleep(1.0)
    r = _uart.read_until_deadline(time.time() + 5.0)
    upload_text = r.decode("utf-8", errors="replace").lower()
    result["upload_response"] = upload_text

    if "error" in upload_text:
        result["error"] = "Recovery upload rejected by bootloader"
        audit("hw.recover", "error", (time.time() - t0) * 1000)
        return result

    # Step 3: Write RAM to flash
    _uart.send_and_read(b"s", timeout=3.0)
    _uart.send_and_read(b"y", timeout=10.0)
    r = _uart.read_until_deadline(time.time() + 10.0)
    flash_text = r.decode("utf-8", errors="replace")
    result["flash_response"] = flash_text
    result["flash_success"] = "ok" in flash_text.lower() or "flashing" in flash_text.lower()

    # Step 4: Return to firmware
    fw = _ensure_firmware()
    result["return_to_firmware"] = fw.get("status", "unknown")

    # Mark this as verified so flash_elf could work if needed
    _verified_ram_hash = file_hash

    result["success"] = result["flash_success"] and "error" not in fw
    result["state"] = "FIRMWARE" if result["success"] else "UNKNOWN"
    audit("hw.recover", "ok" if result["success"] else "error", (time.time() - t0) * 1000)
    return result

def hw_fw_file(path: str = "") -> dict:
    """Report recovery firmware path, size, hash. If path given, update it."""
    global _config
    t0 = time.time()
    result = {"command": "hw.fw_file"}

    # If path provided, update the config
    if path:
        if not os.path.exists(path):
            result["error"] = f"File not found: {path}"
            audit("hw.fw_file", "error", (time.time() - t0) * 1000)
            return result
        if _config is not None:
            _config["recovery_firmware"] = path
        result["updated"] = True
        result["new_path"] = path

    cfg = get_config()
    recovery_path = cfg.get("recovery_firmware")

    if not recovery_path:
        result["error"] = "No recovery_firmware path in profile config"
        result["hint"] = "Call hw.fw_file with path argument to set it"
        audit("hw.fw_file", "error", (time.time() - t0) * 1000)
        return result

    result["path"] = recovery_path
    result["exists"] = os.path.exists(recovery_path)

    if result["exists"]:
        with open(recovery_path, "rb") as f:
            data = f.read()
        result["size"] = len(data)
        result["sha256"] = hashlib.sha256(data).hexdigest()

    audit("hw.fw_file", "ok", (time.time() - t0) * 1000)
    return result

# ---------------------------------------------------------------------------
# Tool registry
# ---------------------------------------------------------------------------

PARAM_COMMAND = {"command": {"type": "string", "description": "Command string to send"}}
PARAM_BINARY = {"binary_path": {"type": "string", "description": "Path to binary file"}}

TOOLS = {
    "hw.help":           {"fn": hw_help,           "desc": "Detailed help guide for the MCP server — states, tools, workflows, firmware commands", "schema": {}},
    "hw.status":         {"fn": hw_status,         "desc": "Probe UART, switch to firmware if in bootloader, report state + firmware commands", "schema": {}},
    "hw.load_elf":       {"fn": load_elf,          "desc": "Upload binary to RAM via bootloader and execute (temporary, gone on reset)", "schema": {"type": "object", "properties": {**PARAM_BINARY}, "required": ["binary_path"]}},
    "hw.flash_elf":      {"fn": flash_elf,         "desc": "Write previously-verified binary to SPI flash (requires prior hw.load_elf of same file, returns to firmware after)", "schema": {"type": "object", "properties": {**PARAM_BINARY}, "required": ["binary_path"]}},
    "hw.uart_terminal":  {"fn": hw_uart_terminal,  "desc": "Send command to firmware debug console (auto-switches to firmware if in bootloader). Commands: sys, id, i2c scan, codec status, codec regs, gpio status, spi status, exit, help", "schema": {"type": "object", "properties": {**PARAM_COMMAND}, "required": ["command"]}},
    "hw.uart_debug":     {"fn": hw_uart_debug,     "desc": "Send raw char/bytes to UART. Listens 0.5s minimum, waits for prompt (up to 10s). Reports timed_out if no prompt. No state management.", "schema": {"type": "object", "properties": {"char": {"type": "string", "description": "Character or string to send raw", "default": "\\r"}}}},
    "hw.recover":        {"fn": hw_recover,        "desc": "Full recovery: flash the known-good recovery firmware and return to firmware. Use after a bad flash bricks the board.", "schema": {}},
    "hw.fw_file":        {"fn": hw_fw_file,        "desc": "Report recovery firmware path, size, SHA-256. Pass path arg to update recovery firmware.", "schema": {"type": "object", "properties": {"path": {"type": "string", "description": "New recovery firmware path (optional)"}}}},
    "hw.release":        {"fn": hw_release,        "desc": "Release UART port so other users/processes can access the board. Server stays running, next call auto-reconnects. Does NOT halt the CPU.", "schema": {}},
}

# ---------------------------------------------------------------------------
# MCP server
# ---------------------------------------------------------------------------

def main():
    import asyncio
    from mcp.server import Server
    from mcp.server.stdio import stdio_server
    from mcp.types import Tool, TextContent

    server = Server("hardware-debug-mcp-v3")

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
