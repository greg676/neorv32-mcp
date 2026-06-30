"""
Identity resolver for hardware-debug MCP server.

Parses firmware responses, matches against expected profile patterns,
and can auto-discover the correct profile from all available profiles.
"""

import re
import json
import hashlib
from pathlib import Path
from typing import Dict, Any, Optional, Tuple, List

DEFAULT_PROFILES_DIR = Path("/mnt/data-1tb/ai-design-studio/profiles")


class IdentityResolver:
    """Resolves hardware identity from firmware responses."""
    
    def __init__(self, profile):
        self.profile = profile
    
    def parse_uart_response(self, response_lines: list) -> Dict[str, Any]:
        """
        Parse UART response lines into structured identity dict.
        
        Handles multiple response formats:
        - Legacy: "clk:100000000 IMEM:131072 DMEM:131072"
        - Enhanced: "USERCODE:00002900 platform:alchitry-ptv2 ..."
        """
        identity = {
            "raw_lines": response_lines,
            "parsed": {}
        }
        
        for line in response_lines:
            line = line.strip()
            
            # Parse "key:value" format
            if ":" in line:
                parts = line.split(":", 1)
                if len(parts) == 2:
                    key = parts[0].strip().lower()
                    val = parts[1].strip()
                    identity["parsed"][key] = val
            
            # Parse legacy "clk:100000000 IMEM:131072 DMEM:131072"
            if "clk:" in line and "IMEM:" in line:
                clk_match = re.search(r'clk:(\d+)', line)
                imem_match = re.search(r'IMEM:(\d+)', line)
                dmem_match = re.search(r'DMEM:(\d+)', line)
                
                if clk_match:
                    identity["parsed"]["clk"] = clk_match.group(1)
                if imem_match:
                    identity["parsed"]["imem"] = imem_match.group(1)
                if dmem_match:
                    identity["parsed"]["dmem"] = dmem_match.group(1)
        
        return identity
    
    def verify_identity(self, parsed_identity: Dict[str, str]) -> Tuple[bool, Dict[str, Any]]:
        """
        Verify parsed identity matches expected profile.
        
        Returns (is_match, details_dict)
        """
        expected = self.profile.expected_firmware_patterns
        details = {
            "checks": {},
            "matched": 0,
            "total": len(expected),
            "usercode_match": None
        }
        
        # Check expected patterns
        for key, expected_val in expected.items():
            actual_val = parsed_identity.get(key, "NOT_FOUND")
            matched = expected_val.lower() in actual_val.lower()
            details["checks"][key] = {
                "expected": expected_val,
                "actual": actual_val,
                "matched": matched
            }
            if matched:
                details["matched"] += 1
        
        # Check USERCODE if present
        usercode = parsed_identity.get("usercode")
        if usercode:
            expected_usercode = self.profile.expected_usercode
            if expected_usercode:
                try:
                    actual_usercode = int(usercode, 16)
                    usercode_match = (actual_usercode == expected_usercode)
                    details["usercode_match"] = {
                        "expected": f"0x{expected_usercode:08X}",
                        "actual": f"0x{actual_usercode:08X}",
                        "matched": usercode_match
                    }
                except ValueError:
                    details["usercode_match"] = {"error": f"Invalid USERCODE: {usercode}"}
        
        # Overall match: all expected patterns found + usercode matches if present
        is_match = details["matched"] == details["total"]
        if details["usercode_match"] and not details["usercode_match"].get("matched", True):
            is_match = False
        
        details["is_match"] = is_match
        return is_match, details
    
    def build_full_identity(self, uart_identity: Dict[str, Any], 
                           jlink_info: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Build complete identity report from all sources."""
        
        full = {
            "profile": {
                "id": self.profile.profile_id,
                "description": self.profile.description,
                "bitstream_version": self.profile.bitstream_version
            },
            "hardware": {
                "board": self.profile.board.get("name", "unknown"),
                "fpga": self.profile.board.get("fpga", "unknown")
            },
            "firmware_report": uart_identity.get("parsed", {}),
            "verification": {}
        }
        
        # Add J-Link info if available
        if jlink_info:
            full["jlink"] = jlink_info
        
        # Run verification
        is_match, details = self.verify_identity(uart_identity.get("parsed", {}))
        full["verification"] = {
            "is_match": is_match,
            "details": details
        }
        
        return full


# ============================================================================
# Auto-Profile Discovery — Self-Identifying System
# ============================================================================

def compute_file_hash(filepath: str) -> Optional[str]:
    """Compute SHA-256 hash of a file."""
    try:
        sha = hashlib.sha256()
        with open(filepath, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                sha.update(chunk)
        return sha.hexdigest()
    except Exception:
        return None


def scan_available_probes() -> Dict[str, Any]:
    """
    Scan for available debug probes on the system.
    
    Returns dict of probe types and their availability.
    """
    import os
    import subprocess
    
    probes = {
        "segger_jlink": {"available": False, "details": ""},
        "xilinx_hw_manager": {"available": False, "details": ""},
        "picoprobe": {"available": False, "details": ""},
    }
    
    # Check SEGGER J-Link
    try:
        result = subprocess.run(
            ["JLinkExe", "-device", "RISC-V", "-if", "JTAG", "-speed", "1000",
             "-autoconnect", "1", "-CommanderScript", "-"],
            input="exit\n", capture_output=True, text=True, timeout=10
        )
        if "Connected" in result.stdout or "J-Link" in result.stdout:
            probes["segger_jlink"]["available"] = True
            # Extract serial/version
            for line in result.stdout.split("\n"):
                if "S/N" in line or "serial" in line.lower():
                    probes["segger_jlink"]["details"] = line.strip()
                    break
    except Exception:
        pass
    
    # Check Xilinx/AMD Hardware Manager
    try:
        result = subprocess.run(
            ["which", "hw_server"], capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0:
            probes["xilinx_hw_manager"]["available"] = True
            probes["xilinx_hw_manager"]["details"] = result.stdout.strip()
    except Exception:
        pass
    
    # Check Picoprobe (OpenOCD with RP2040)
    try:
        result = subprocess.run(
            ["which", "openocd"], capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0:
            # Check if RP2040/Picoprobe is connected via USB
            lsusb = subprocess.run(
                ["lsusb"], capture_output=True, text=True, timeout=5
            )
            if "RP2040" in lsusb.stdout or "Picoprobe" in lsusb.stdout or "2e8a" in lsusb.stdout:
                probes["picoprobe"]["available"] = True
                probes["picoprobe"]["details"] = "RP2040 detected via USB"
    except Exception:
        pass
    
    return probes


def auto_discover_profile(
    uart_identity: Dict[str, str],
    profiles_dir: Optional[Path] = None,
    available_probes: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """
    Auto-discover which profile matches the connected hardware.
    
    This is the self-identifying core: reads firmware identity from UART,
    scans all available profiles, and finds the best match.
    
    Returns:
        {
            "matched_profile": "neorv_basic_plus" or None,
            "candidates": [...ranked list of profiles with match scores...],
            "probes_detected": {...},
            "recommendation": "Use profile X" or "No matching profile found"
        }
    """
    if profiles_dir is None:
        profiles_dir = DEFAULT_PROFILES_DIR
    
    if available_probes is None:
        available_probes = scan_available_probes()
    
    candidates = []
    
    for profile_file in sorted(profiles_dir.glob("*.json")):
        try:
            with open(profile_file) as f:
                data = json.load(f)
        except Exception:
            continue
        
        if data.get("profile_version", "1") not in ("2.0", "2.1"):
            continue
        
        profile_id = data.get("profile_id", profile_file.stem)
        expected = data.get("hardware", {}).get("cpu_domain", {}).get(
            "firmware_identity", {}).get("expected_patterns", {})
        
        if not expected:
            continue
        
        # Score: count how many expected patterns match
        score = 0
        total = len(expected)
        match_details = {}
        
        for key, expected_val in expected.items():
            actual_val = uart_identity.get(key, "NOT_FOUND")
            matched = expected_val.lower() in actual_val.lower()
            if matched:
                score += 1
            match_details[key] = {
                "expected": expected_val,
                "actual": actual_val,
                "matched": matched
            }
        
        # Bonus: check USERCODE
        usercode = uart_identity.get("usercode")
        usercode_match = False
        if usercode:
            bitstream = data.get("hardware", {}).get("fpga_domain", {}).get(
                "bitstream_identity", {})
            expected_uc = bitstream.get("expected_usercode")
            if expected_uc:
                try:
                    usercode_match = int(usercode, 16) == int(expected_uc, 16)
                    if usercode_match:
                        score += 2  # USERCODE match is a strong signal
                except ValueError:
                    pass
        
        # Check probe compatibility
        profile_probes = data.get("hardware", {}).get("fpga_domain", {}).get("probes", [])
        probe_match = False
        for probe in profile_probes:
            probe_type = probe.get("type")
            if probe_type in available_probes and available_probes[probe_type]["available"]:
                probe_match = True
                break
        
        candidates.append({
            "profile_id": profile_id,
            "description": data.get("description", ""),
            "score": score,
            "total_patterns": total,
            "match_pct": round(score / total * 100, 1) if total > 0 else 0,
            "usercode_match": usercode_match,
            "probe_compatible": probe_match,
            "match_details": match_details,
        })
    
    # Sort by score descending
    candidates.sort(key=lambda c: (c["usercode_match"], c["probe_compatible"], c["score"]), reverse=True)
    
    best = candidates[0] if candidates else None
    
    return {
        "matched_profile": best["profile_id"] if best and best["score"] > 0 else None,
        "confidence": best["match_pct"] if best else 0,
        "candidates": candidates,
        "probes_detected": available_probes,
        "recommendation": (
            f"Use profile '{best['profile_id']}' ({best['match_pct']}% match)"
            if best and best["score"] > 0
            else "No matching profile found — create a new profile"
        )
    }


def verify_artifacts(profile_data: Dict[str, Any], workspace_root: str = "/mnt/data-1tb/ai-design-studio") -> Dict[str, Any]:
    """
    Verify that .elf and .bit artifacts exist and match known-good hashes.
    
    Returns hash verification report.
    """
    artifacts = profile_data.get("artifacts", {})
    result = {
        "firmware": {"status": "unknown", "details": {}},
        "bitstream": {"status": "unknown", "details": {}},
    }
    
    # Check firmware (.elf)
    fw = artifacts.get("firmware", {})
    elf_path = fw.get("elf_path")
    if elf_path:
        full_path = f"{workspace_root}/{elf_path}"
        try:
            current_hash = compute_file_hash(full_path)
            expected_hash = fw.get("elf_sha256", "UNKNOWN")
            result["firmware"] = {
                "status": "match" if current_hash == expected_hash else "mismatch",
                "path": full_path,
                "current_sha256": current_hash,
                "expected_sha256": expected_hash,
                "version": fw.get("version", "unknown"),
            }
        except Exception as e:
            result["firmware"] = {"status": "error", "error": str(e)}
    else:
        result["firmware"] = {"status": "no_path_configured"}
    
    # Check bitstream (.bit)
    bs = artifacts.get("bitstream", {})
    bit_path = bs.get("bit_path")
    if bit_path:
        full_path = f"{workspace_root}/{bit_path}"
        try:
            current_hash = compute_file_hash(full_path)
            expected_hash = bs.get("bit_sha256", "UNKNOWN")
            result["bitstream"] = {
                "status": "match" if current_hash == expected_hash else "mismatch",
                "path": full_path,
                "current_sha256": current_hash,
                "expected_sha256": expected_hash,
                "usercode": bs.get("usercode", "unknown"),
                "version": bs.get("version", "unknown"),
            }
        except Exception as e:
            result["bitstream"] = {"status": "error", "error": str(e)}
    else:
        result["bitstream"] = {"status": "no_path_configured"}
    
    return result


def stamp_artifact_hashes(profile_path: str, workspace_root: str = "/mnt/data-1tb/ai-design-studio") -> Dict[str, Any]:
    """
    Compute and stamp SHA-256 hashes into the profile's artifacts section.
    
    This is called after a build to lock in the known-good hashes.
    """
    with open(profile_path) as f:
        profile = json.load(f)
    
    artifacts = profile.get("artifacts", {})
    stamped = {}
    
    # Stamp firmware
    fw = artifacts.get("firmware", {})
    for key in ("elf_path", "bin_path"):
        path = fw.get(key)
        if path:
            full = f"{workspace_root}/{path}"
            h = compute_file_hash(full)
            if h:
                suffix = key.replace("_path", "_sha256")
                fw[suffix] = h
                stamped[key] = h
    
    # Stamp bitstream
    bs = artifacts.get("bitstream", {})
    bit_path = bs.get("bit_path")
    if bit_path:
        full = f"{workspace_root}/{bit_path}"
        h = compute_file_hash(full)
        if h:
            bs["bit_sha256"] = h
            stamped["bit_path"] = h
    
    # Write back
    profile["artifacts"]["firmware"] = fw
    profile["artifacts"]["bitstream"] = bs
    
    with open(profile_path, "w") as f:
        json.dump(profile, f, indent=2)
    
    return {
        "profile": profile_path,
        "stamped_hashes": stamped,
        "success": True
    }
