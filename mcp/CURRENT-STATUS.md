# Debug Commands — Current Status

**Date:** 2026-06-22 18:50 PDT  
**Status:** Core implementation complete, parameter passing blocked

---

## ✅ What's Working

### Hardware Detection
- ✅ J-Link probe detection — `dbg.status` sees J-Link
- ✅ UART port detection — finds `/dev/ttyACM0`
- ⚠️ State auto-detect — Works but needs refinement

### NeoRV32 Bootloader (Currently Running)
```
Available commands:
  h: Help
  i: System info (shows HWV, CLK, MISA, etc.)
  r: Restart
  u: Upload via UART (8-byte header + binary)
  l: SPI flash - load
  s: SPI flash - program
  e: Start executable
  x: Exit
```

**Current state:** Board is in bootloader (LED blinking ~2s)

### SPI Flash Status
```
l: SPI flash - load
  → "Loading from SPI flash @0x00400000... ERROR_DEVICE"
```

**Interpretation:** Flash chip not responding
- Either not soldered (W25Q64 footprint empty)
- Or CS0 pin mapping issue
- Or SPI peripheral not initialized

---

## ⚠️ Blocked: MCP Parameter Passing

The MCP server cannot receive arguments from HTTP requests.

**Symptom:**
```bash
curl -X POST .../dbg.write -d '{"binary_path": "/path/to/file"}'
→ Error: "dbg_write() missing 1 required positional argument: 'binary_path'"
```

**Root cause:** The MCP SDK's `inputSchema` is empty `{}` for all tools. The OpenAPI bridge doesn't know how to map JSON parameters to Python function arguments.

**Fix needed:** Add proper parameter schemas to the Tool definitions.

---

## 🔧 Manual Workaround (Direct UART/J-Link)

Until MCP parameter passing is fixed, use direct commands:

### Via UART (Bootloader)
```bash
stty -F /dev/ttyACM0 19200 raw -echo

# Get help
echo "h" > /dev/ttyACM0 && cat /dev/ttyACM0

# System info
echo "i" > /dev/ttyACM0 && cat /dev/ttyACM0

# Try SPI flash load
echo "l" > /dev/ttyACM0 && cat /dev/ttyACM0
# → ERROR_DEVICE (flash not responding)
```

### Via J-Link (Direct RAM Write)
```bash
cd ~/Desktop/designs/ptv2/vivado_neorv32/platforms/alchitry-platinum-v2/firmware/debug_console

JLinkExe -device RISC-V -if JTAG -speed 1000 -autoconnect 1 \
  -JTAGConf "-1,-1" -CommanderScript flash.jlink
```

---

## Concept Clarification (As Requested)

| Term | Meaning | When to Use |
|------|---------|-------------|
| **WRITE** | Load to MCU RAM via J-Link | Temporary, for testing during development |
| **FLASH** | Program external SPI flash | Permanent, only after GitHub validation |
| **UART Upload** | NeoRV32 bootloader protocol | Different from J-Link, 8-byte header |

### WRITE (dbg.write)
- **Method:** J-Link `loadbin` → `wreg pc` → `go`
- **Speed:** ~2 seconds
- **Persistence:** Gone on reset
- **Use case:** Rapid iteration, debugging

### FLASH (dbg.flash)
- **Methods:** J-Link SPI direct OR bootloader `s` command
- **Speed:** ~10-30 seconds (erase + program)
- **Persistence:** Survives power cycle
- **Use case:** Production, releases
- **⚠️ Rule:** Only flash code pushed to GitHub!

### UART Upload (bootloader `u` command)
- **Protocol:** 8-byte header + binary data + checksum
- **Speed:** Depends on baud rate
- **Use case:** Recovery when J-Link unavailable

---

## What's Next

### Priority 1: Fix MCP Parameter Passing
- Add `inputSchema` with proper parameter definitions
- Map JSON args to Python function kwargs
- Test with curl, then OWUI

### Priority 2: Flash Chip Investigation
- Check if W25Q64 is physically soldered
- Verify SPI CS0 pin mapping in XDC
- Test SPI communication from NeoRV32

### Priority 3: Debug Console Upgrade
- Add `md`/`mw` (memory dump/write) commands
- Add `regs` (register dump) command
- Enable standalone debugging without J-Link

---

## GitHub Integration

Current repo: `greg676/vivado_neorv32`  
Structure: Unified three-pillar architecture

When ready to commit:
```bash
./platforms/alchitry-platinum-v2/scripts/save-to-github.sh \
    "fix: MCP parameter schemas for debug commands"
```

---

## Summary

The **abstract debug commands are implemented** but **parameter passing is blocked**. The **bootloader is running and responding**. The **flash chip is not responding** (hardware issue to investigate). The **concepts are now clear** (WRITE vs FLASH vs UART upload).

The path forward:
1. Fix MCP parameter schemas
2. Investigate flash chip hardware
3. Proceed with end-to-end testing via OWUI
