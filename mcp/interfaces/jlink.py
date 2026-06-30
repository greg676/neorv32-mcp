"""
J-Link interface for hardware-debug MCP server.

Wraps Segger J-Link commander for RISC-V debug operations.
"""

import subprocess
import re
from typing import Dict, Any, Optional

class JLinkInterface:
    """Manages J-Link connection for RISC-V debugging."""
    
    def __init__(self, device: str = "RISC-V", interface: str = "JTAG", 
                 speed: int = 1000, enabled: bool = True):
        self.device = device
        self.interface = interface
        self.speed = speed  # 1000 kHz (1 MHz) — codecbot proven
        self.enabled = enabled  # If False, probe() always returns False
        self._available: Optional[bool] = None
    
    def probe(self) -> bool:
        """Check if J-Link is physically connected (USB device present).
        
        Only checks lsusb — does NOT call JLinkExe (which pops up GUI dialogs
        when the probe is bricked). If the probe is present but corrupted,
        the actual command() call will fail with "Out of sync".
        
        Returns False immediately if self.enabled is False (probe_mode=off).
        Does NOT cache — re-checks every call so we catch disconnects.
        """
        if not self.enabled:
            return False
        try:
            result = subprocess.run(
                ["lsusb"],
                capture_output=True, text=True, timeout=5
            )
            # SEGGER vendor ID is 1366 (0x0586)
            self._available = "SEGGER" in result.stdout or "1366:" in result.stdout
            return self._available
        except Exception:
            self._available = False
            return False
    
    def command(self, cmd_script: str) -> Dict[str, Any]:
        """Execute J-Link commands and return parsed result."""
        try:
            result = subprocess.run(
                ["JLinkExe", "-device", self.device, "-if", self.interface,
                 "-speed", str(self.speed), "-autoconnect", "1",
                 "-JTAGConf", "-1,-1", "-CommanderScript", "-"],
                input=cmd_script,
                capture_output=True,
                text=True,
                timeout=30
            )
            return {
                "stdout": result.stdout,
                "stderr": result.stderr,
                "returncode": result.returncode,
                "success": result.returncode == 0
            }
        except subprocess.TimeoutExpired:
            return {"error": "J-Link command timed out", "success": False}
        except Exception as e:
            return {"error": str(e), "success": False}
    
    def reset_and_halt(self) -> Dict[str, Any]:
        """Reset and halt the CPU."""
        script = "r\nhalt\nexit\n"
        return self.command(script)
    
    def load_binary(self, binary_path: str, address: str = "0x00000000") -> Dict[str, Any]:
        """Load binary to RAM and start execution."""
        script = f"""r
halt
loadbin {binary_path} {address}
wreg pc {address}
go
exit
"""
        return self.command(script)
    
    def read_memory(self, address: str, size: int = 4) -> Dict[str, Any]:
        """Read memory location."""
        script = f"mem {address}, {size}\nexit\n"
        result = self.command(script)
        return result
    
    def read_registers(self) -> Dict[str, Any]:
        """Read all CPU registers."""
        script = "regs\nexit\n"
        result = self.command(script)
        
        if result.get("success"):
            stdout = result.get("stdout", "")
            registers = {}
            
            # Parse register lines like "PC = 00000000"
            for line in stdout.split('\n'):
                match = re.match(r'(\w+)\s*=\s*([0-9A-Fa-f]+)', line.strip())
                if match:
                    reg_name = match.group(1).lower()
                    reg_value = match.group(2)
                    registers[reg_name] = reg_value
            
            result["registers"] = registers
        
        return result
    
    def step(self, count: int = 1) -> Dict[str, Any]:
        """Execute one or more instructions."""
        steps = "\n".join(["step" for _ in range(count)])
        script = f"{steps}\nexit\n"
        return self.command(script)
    
    def get_pc(self) -> Optional[str]:
        """Get current program counter."""
        result = self.read_registers()
        if "registers" in result:
            return result["registers"].get("pc")
        return None
