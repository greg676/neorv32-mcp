"""
UART interface for hardware-debug MCP server.

Handles connection, command sending, and response parsing for FTDI UART.
"""

import serial
import time
import threading
from typing import Optional, List, Dict, Any

class UARTInterface:
    """Manages UART connection to NeoRV32 debug console."""
    
    def __init__(self, port: str = "/dev/ttyUSB0", baud: int = 19200,
                 timeout: float = 2.0):
        self.port = port
        self.baud = baud
        self.timeout = timeout
        self._uart: Optional[serial.Serial] = None
        # RLock so nested calls from the same thread don't deadlock; also
        # ensures a thread that is interrupted still holds the lock in a
        # recoverable way.
        self._lock = threading.RLock()
        self._active_port: Optional[str] = None
    
    @property
    def is_connected(self) -> bool:
        return self._uart is not None and self._uart.is_open
    
    @property
    def active_port(self) -> Optional[str]:
        return self._active_port
    
    def connect(self) -> bool:
        """Open the ONE configured UART port from the profile.

        There is no fallback. If the configured port is missing, the
        hardware is not in the expected state and the caller must stop
        and fix it.
        """
        import os

        if not os.path.exists(self.port):
            raise RuntimeError(
                f"FATAL: configured UART port {self.port} does not exist. "
                f"Check USB connection and udev/permissions. No fallback port is allowed."
            )

        try:
            self._uart = serial.Serial(self.port, self.baud, timeout=0.1)
            self._uart.reset_input_buffer()
            self._uart.reset_output_buffer()
            self._active_port = self.port
            return True
        except Exception as e:
            raise RuntimeError(
                f"FATAL: cannot open configured UART port {self.port}: {e}"
            )
    
    def disconnect(self):
        """Close UART connection."""
        if self._uart and self._uart.is_open:
            self._uart.close()
        self._uart = None
        self._active_port = None
    
    def send_raw(self, data: str):
        """Send raw bytes without expecting response."""
        if self._uart and self._uart.is_open:
            self._uart.write(data.encode('utf-8'))
            self._uart.flush()
    
    def read_all(self, timeout: float = 1.0) -> List[str]:
        """Read all available data from UART."""
        if not self._uart or not self._uart.is_open:
            return []
        
        lines = []
        start = time.time()
        buffer = b""
        
        while (time.time() - start) < timeout:
            if self._uart.in_waiting:
                chunk = self._uart.read(self._uart.in_waiting)
                buffer += chunk
            else:
                time.sleep(0.05)
        
        if buffer:
            text = buffer.decode('utf-8', errors='replace')
            lines = [l.strip() for l in text.split('\r\n') if l.strip()]
        
        return lines
    
    def _send_bytes(self, data: bytes):
        """Low-level send while holding the lock. Caller must hold _lock."""
        if not self._uart or not self._uart.is_open:
            raise RuntimeError("UART not open")
        self._uart.reset_input_buffer()
        self._uart.write(data)
        self._uart.flush()

    def _read_until_deadline(self, deadline: float, stop_chars: bytes = b">\r\n") -> bytes:
        """Read until deadline or stop_chars seen. Caller must hold _lock."""
        if not self._uart or not self._uart.is_open:
            return b""
        buffer = b""
        saw_stop = False
        while time.time() < deadline:
            n = self._uart.in_waiting
            if n:
                chunk = self._uart.read(n)
                buffer += chunk
                if any(c in buffer for c in stop_chars):
                    saw_stop = True
                    # One short drain after stop, then return quickly
                    time.sleep(0.05)
                    n2 = self._uart.in_waiting
                    if n2:
                        buffer += self._uart.read(n2)
                    break
            elif saw_stop:
                break
            else:
                time.sleep(0.02)
        return buffer

    def _read_until_prompt(self, deadline: float) -> bytes:
        """Read until firmware prompt '> ' appears, or deadline. Caller holds _lock."""
        if not self._uart or not self._uart.is_open:
            return b""
        buffer = b""
        saw_prompt = False
        while time.time() < deadline:
            n = self._uart.in_waiting
            if n:
                chunk = self._uart.read(n)
                buffer += chunk
                if b"> " in buffer or b">\r\n" in buffer:
                    saw_prompt = True
                    # Short drain after prompt
                    time.sleep(0.05)
                    n2 = self._uart.in_waiting
                    if n2:
                        buffer += self._uart.read(n2)
                    break
            elif saw_prompt:
                break
            else:
                time.sleep(0.02)
        return buffer

    def send_command(self, cmd: str, timeout: float = 2.0) -> Dict[str, Any]:
        """
        Send a command and collect response.
        
        Returns dict with:
        - command: the command sent
        - echo: echoed command line
        - response: list of response lines
        - raw: raw response text
        - line_count: number of response lines
        - error: error message if failed
        """
        if not self._uart or not self._uart.is_open:
            try:
                self.connect()
            except Exception as e:
                return {"error": f"UART not connected at {self.port}: {e}", "command": cmd}
        
        with self._lock:
            try:
                # Determine termination based on mode:
                # Bootloader (CMD:>): single char, NO termination
                # Firmware (debug console): string + \r (carriage return)
                if len(cmd) == 1:
                    self._send_bytes(cmd.encode('utf-8'))
                    deadline = time.time() + timeout
                    buffer = self._read_until_deadline(deadline)
                else:
                    self._send_bytes((cmd + "\r").encode('utf-8'))
                    deadline = time.time() + timeout
                    buffer = self._read_until_prompt(deadline)
                
                # Parse response
                raw = buffer.decode('utf-8', errors='replace')
                lines = [l.strip() for l in raw.split('\r\n') if l.strip()]
                
                # First line is echo, rest is response
                if lines and cmd in lines[0]:
                    actual_response = lines[1:]
                else:
                    actual_response = lines
                
                return {
                    "command": cmd,
                    "echo": lines[0] if lines else "",
                    "response": actual_response,
                    "raw": raw,
                    "line_count": len(actual_response)
                }
            except Exception as e:
                return {"error": str(e), "command": cmd}

    def send_raw_and_read(self, data: bytes, timeout: float = 2.0) -> Dict[str, Any]:
        """Send raw bytes and read response. Used by server debug probes."""
        if not self._uart or not self._uart.is_open:
            try:
                self.connect()
            except Exception as e:
                return {"error": f"UART not connected at {self.port}: {e}"}
        
        with self._lock:
            try:
                self._send_bytes(data)
                deadline = time.time() + timeout
                buffer = self._read_until_deadline(deadline)
                raw = buffer.decode('utf-8', errors='replace')
                lines = [l.strip() for l in raw.split('\r\n') if l.strip()]
                return {
                    "raw": raw,
                    "response": lines,
                    "bytes": len(buffer),
                }
            except Exception as e:
                return {"error": str(e)}
    
    def detect_state(self, timeout: float = 2.0) -> str:
        """Auto-detect what interface is on the other end.
        
        Uses a hard deadline and never blocks longer than timeout.
        """
        if not self._uart or not self._uart.is_open:
            try:
                self.connect()
            except Exception:
                return "NO_RESPONSE"
        
        with self._lock:
            try:
                self._send_bytes(b"\r")
                deadline = time.time() + timeout
                buffer = self._read_until_deadline(deadline)
                response_text = buffer.decode('utf-8', errors='replace').lower()
                
                if "cmd:>" in response_text:
                    return "BOOTLOADER"
                
                if ">" in response_text and any(x in response_text for x in ["sys", "i2c", "gpio", "spi", "codec"]):
                    return "DEBUG_CONSOLE"
                
                if "neorv32" in response_text:
                    return "BOOTLOADER"
                
                return "UNKNOWN"
            except Exception:
                return "UNKNOWN"
