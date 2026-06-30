"""
Profile loader for hardware-debug MCP server.

Loads platform profiles from JSON files and provides typed access.
"""

import json
import os
from pathlib import Path
from typing import Dict, Any, Optional

DEFAULT_PROFILE_DIR = Path("/mnt/data-1tb/ai-design-studio/profiles")

class HardwareProfile:
    """Typed wrapper for platform profile JSON."""
    
    def __init__(self, data: Dict[str, Any]):
        self._data = data
        self.profile_id = data.get("profile_id", "unknown")
        self.description = data.get("description", "")
        
    @property
    def hardware(self) -> Dict[str, Any]:
        return self._data.get("hardware", {})
    
    @property
    def board(self) -> Dict[str, Any]:
        return self.hardware.get("board", {})
    
    @property
    def fpga_domain(self) -> Dict[str, Any]:
        return self.hardware.get("fpga_domain", {})
    
    @property
    def cpu_domain(self) -> Dict[str, Any]:
        return self.hardware.get("cpu_domain", {})
    
    @property
    def peripherals(self) -> Dict[str, Any]:
        return self._data.get("peripherals", {})
    
    @property
    def expected_usercode(self) -> Optional[int]:
        bitstream = self.fpga_domain.get("bitstream_identity", {})
        usercode = bitstream.get("expected_usercode")
        if usercode:
            return int(usercode, 16) if isinstance(usercode, str) else usercode
        return None
    
    @property
    def bitstream_version(self) -> str:
        bitstream = self.fpga_domain.get("bitstream_identity", {})
        major = bitstream.get("version_major", 0)
        minor = bitstream.get("version_minor", 0)
        patch = bitstream.get("version_patch", 0)
        return f"{major}.{minor}.{patch}"
    
    @property
    def uart_config(self) -> Dict[str, Any]:
        """Get primary UART configuration."""
        interfaces = self.cpu_domain.get("console_interfaces", [])
        for iface in interfaces:
            if iface.get("type") == "ftdi_uart":
                return iface
        return {}
    
    @property
    def probes(self) -> list:
        """Get all available debug probes (v2.1+)."""
        return self.fpga_domain.get("probes", [])
    
    @property
    def primary_probe(self) -> Dict[str, Any]:
        """Get the highest-priority probe."""
        probes = self.probes
        if probes:
            return sorted(probes, key=lambda p: p.get("priority", 99))[0]
        return {}
    
    @property
    def jlink_config(self) -> Dict[str, Any]:
        """Get J-Link config from probes (v2.1) or legacy jtag_interface (v2.0)."""
        # v2.1: look in probes array
        for probe in self.probes:
            if probe.get("type") == "segger_jlink":
                return probe
        # v2.0 fallback: legacy jtag_interface
        legacy = self.cpu_domain.get("jtag_interface", {})
        if legacy:
            return legacy
        return {}
    
    @property
    def artifacts(self) -> Dict[str, Any]:
        """Get artifact paths and hashes (v2.1+)."""
        return self._data.get("artifacts", {})
    
    @property
    def firmware_artifact(self) -> Dict[str, Any]:
        return self.artifacts.get("firmware", {})
    
    @property
    def bitstream_artifact(self) -> Dict[str, Any]:
        return self.artifacts.get("bitstream", {})
    
    @property
    def firmware_identity_command(self) -> str:
        return self.cpu_domain.get("firmware_identity", {}).get("command", "sys")
    
    @property
    def expected_firmware_patterns(self) -> Dict[str, str]:
        return self.cpu_domain.get("firmware_identity", {}).get("expected_patterns", {})
    
    def get_i2c_device(self, addr: str) -> Optional[Dict[str, Any]]:
        devices = self.peripherals.get("i2c", {}).get("devices", {})
        return devices.get(addr)
    
    def get_spi_device(self, name: str) -> Optional[Dict[str, Any]]:
        devices = self.peripherals.get("spi", {}).get("devices", {})
        return devices.get(name)
    
    def to_dict(self) -> Dict[str, Any]:
        return self._data


def load_profile(profile_id: str, profile_dir: Optional[Path] = None) -> HardwareProfile:
    """Load a profile by ID from the profiles directory."""
    if profile_dir is None:
        profile_dir = DEFAULT_PROFILE_DIR
    
    profile_path = profile_dir / f"{profile_id}.json"
    if not profile_path.exists():
        raise FileNotFoundError(f"Profile not found: {profile_path}")
    
    with open(profile_path) as f:
        data = json.load(f)
    
    return HardwareProfile(data)


def list_profiles(profile_dir: Optional[Path] = None) -> list:
    """List all available profile IDs."""
    if profile_dir is None:
        profile_dir = DEFAULT_PROFILE_DIR
    
    profiles = []
    for f in profile_dir.glob("*.json"):
        try:
            with open(f) as fh:
                data = json.load(fh)
                profiles.append({
                    "id": data.get("profile_id", f.stem),
                    "description": data.get("description", ""),
                    "file": str(f)
                })
        except Exception:
            pass
    return profiles
