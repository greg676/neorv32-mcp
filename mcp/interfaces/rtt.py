"""
SEGGER RTT interface for hardware-debug MCP server.

Uses pylink-square's native RTT API — NOT subprocess JLinkExe calls.
This keeps a persistent J-Link connection so RTT buffers stay alive.

Architecture:
  Host (pylink) ──USB──► J-Link Probe ──JTAG──► Target RAM (RTT control block)

The target firmware writes to an "up" buffer, the host reads it via pylink.
The host writes to a "down" buffer, the target reads it via firmware.
"""

import time
from typing import Dict, Any, Optional

try:
    import pylink
    PYLINK_AVAILABLE = True
except ImportError:
    PYLINK_AVAILABLE = False


class RTTInterface:
    """
    SEGGER RTT console interface via pylink native API.

    Maintains a persistent J-Link connection for RTT read/write.
    """

    def __init__(self, jlink_iface=None, rtt_address: int = None,
                 device: str = "RISC-V", interface: str = "JTAG", speed: int = 1000,
                 enabled: bool = True):
        self._jlink = jlink_iface  # Reference to JLinkInterface (may share connection)
        self.rtt_address = rtt_address  # None = auto-detect (J-Link scans RAM)
        self.device = device
        self.interface = interface
        self.speed = speed
        self.enabled = enabled  # If False, probe() always returns False (no pylink calls)
        self._pylink_jlink = None  # pylink.JLink instance
        self._connected = False
        self._rtt_started = False

    def _ensure_connection(self) -> bool:
        """Ensure we have a live pylink J-Link connection."""
        if self._pylink_jlink is not None and self._pylink_jlink.connected():
            return True

        if not PYLINK_AVAILABLE:
            return False

        try:
            self._pylink_jlink = pylink.JLink()
            self._pylink_jlink.open()
            self._pylink_jlink.connect(self.device, self.speed)
            self._connected = True
            return True
        except Exception:
            self._connected = False
            return False

    def probe(self) -> bool:
        """Check if RTT is available on the target."""
        if not self.enabled:
            return False
        if not self._ensure_connection():
            return False

        try:
            # Try to start RTT — J-Link will scan for "SEGGER RTT" magic in RAM
            if self.rtt_address is not None:
                self._pylink_jlink.rtt_start(self.rtt_address)
            else:
                self._pylink_jlink.rtt_start()

            # Give it a moment to find the control block
            time.sleep(0.3)

            status = self._pylink_jlink.rtt_get_status()
            self._rtt_started = True
            return True
        except Exception:
            self._rtt_started = False
            return False

    def connect(self) -> bool:
        """Start RTT session."""
        if self._rtt_started:
            return True

        if not self._ensure_connection():
            return False

        try:
            if self.rtt_address is not None:
                self._pylink_jlink.rtt_start(self.rtt_address)
            else:
                self._pylink_jlink.rtt_start()

            time.sleep(0.3)
            self._rtt_started = True
            return True
        except Exception:
            self._rtt_started = False
            return False

    def disconnect(self):
        """Stop RTT session."""
        if self._pylink_jlink and self._rtt_started:
            try:
                self._pylink_jlink.rtt_stop()
            except Exception:
                pass
        self._rtt_started = False

    def read(self, channel: int = 0, timeout: float = 2.0) -> Dict[str, Any]:
        """
        Read from RTT up-channel (target → host).

        Args:
            channel: RTT channel number (default 0 = terminal)
            timeout: Read timeout in seconds

        Returns dict with response data.
        """
        if not self._rtt_started and not self.connect():
            return {"error": "RTT not connected"}

        try:
            # Poll for data with timeout
            start = time.time()
            all_data = []

            while (time.time() - start) < timeout:
                data = self._pylink_jlink.rtt_read(channel, 1024)
                if data:
                    all_data.extend(data)
                else:
                    time.sleep(0.05)

            if all_data:
                text = bytes(all_data).decode('utf-8', errors='replace')
            else:
                text = ""

            return {
                "channel": channel,
                "data": text,
                "bytes_read": len(all_data),
                "success": True
            }
        except Exception as e:
            return {"error": str(e), "channel": channel}

    def write(self, data: str, channel: int = 0) -> Dict[str, Any]:
        """
        Write to RTT down-channel (host → target).

        Args:
            data: String to send
            channel: RTT channel number (default 0 = terminal)
        """
        if not self._rtt_started and not self.connect():
            return {"error": "RTT not connected"}

        try:
            byte_data = list(data.encode('utf-8'))
            written = self._pylink_jlink.rtt_write(channel, byte_data)

            return {
                "channel": channel,
                "bytes_written": written,
                "data_sent": data,
                "success": True
            }
        except Exception as e:
            return {"error": str(e), "channel": channel}

    def send_command(self, cmd: str, timeout: float = 2.0) -> Dict[str, Any]:
        """
        Send a command via RTT and collect response.

        This mirrors UARTInterface.send_command() for drop-in compatibility.
        """
        # Write command + newline
        write_result = self.write(cmd + "\r\n")
        if "error" in write_result:
            return write_result

        # Wait for response
        time.sleep(0.3)

        # Read response
        read_result = self.read(timeout=timeout)

        if "error" in read_result:
            return read_result

        data = read_result.get("data", "")
        lines = [l.strip() for l in data.split('\n') if l.strip()]

        return {
            "command": cmd,
            "echo": lines[0] if lines else "",
            "response": lines[1:] if len(lines) > 1 else [],
            "raw": data,
            "line_count": len(lines) - 1 if lines else 0,
            "transport": "rtt"
        }

    @property
    def is_connected(self) -> bool:
        return self._rtt_started and self._connected

    @property
    def is_available(self) -> bool:
        if not self._connected:
            return self._ensure_connection()
        return self._connected

    def close(self):
        """Clean up — stop RTT and close J-Link."""
        self.disconnect()
        if self._pylink_jlink:
            try:
                self._pylink_jlink.close()
            except Exception:
                pass
            self._pylink_jlink = None
        self._connected = False
