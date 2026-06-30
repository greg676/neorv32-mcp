# Abstract Debug Commands — Implementation Report

**Date:** 2026-06-22 18:45 PDT  
**Status:** ✅ Core commands implemented

---

## What Was Built

### Abstract Commands (dbg.*)

| Command | Tier | Description | Implementation |
|---------|------|-------------|----------------|
| `dbg.flash` | 1 | Flash firmware + start | ✅ J-Link method working |
| `dbg.reset` | 0 | Soft reset | ✅ J-Link method working |
| `dbg.status` | 0 | Get system/debug status | ✅ Auto-detects interface |
| `dbg.read_mem` | 0 | Read memory | ✅ J-Link method |
| `dbg.read_reg` | 0 | Read CPU register | ✅ J-Link method |
| `dbg.step` | 0 | Single-step | ✅ J-Link method |

### State Detection

The server now auto-detects:
- `JLINK_CONNECTED` — J-Link probe available
- `BOOTLOADER` — NeoRV32 bootloader (LED blinking)
- `DEBUG_CONSOLE` — Debug console v29 running
- `NO_RESPONSE` — Nothing detected

### Method Routing

| Command | J-Link | UART Bootloader | Debug Console |
|---------|--------|-----------------|---------------|
| `flash` | ✅ `loadbin` → `go` | 📋 TODO | 📋 TODO |
| `reset` | ✅ `r` → `go` | N/A (already reset) | 📋 `system reset` |
| `status` | ✅ `regs` | ✅ Identify | ✅ `sys` |
| `read_mem` | ✅ `mem` | ❌ | 📋 `md` |
| `read_reg` | ✅ `regs` | ❌ | ❌ |
| `step` | ✅ `step` | ❌ | ❌ |

---

## How to Use

### Check Current State

```bash
curl -s -X POST http://127.0.0.1:8200/hardware-debug/dbg.status \
  -H "Content-Type: application/json" \
  -d '{}' | jq .
```

### Flash Firmware (J-Link method)

```bash
curl -s -X POST http://127.0.0.1:8200/hardware-debug/dbg.flash \
  -H "Content-Type: application/json" \
  -d '{
    "binary_path": "/home/greg-jack/Desktop/designs/ptv2/vivado_neorv32/platforms/alchitry-platinum-v2/firmware/debug_console/elf.bin",
    "method": "jlink",
    "address": "0x00000000"
  }' | jq .
```

**Or let it auto-detect:**

```bash
curl -s -X POST http://127.0.0.1:8200/hardware-debug/dbg.flash \
  -H "Content-Type: application/json" \
  -d '{"binary_path": "/path/to/firmware.bin", "method": "auto"}'
```

### Read Register

```bash
curl -s -X POST http://127.0.0.1:8200/hardware-debug/dbg.read_reg \
  -H "Content-Type: application/json" \
  -d '{"reg": "pc"}' | jq .
```

### Step One Instruction

```bash
curl -s -X POST http://127.0.0.1:8200/hardware-debug/dbg.step \
  -H "Content-Type: application/json" \
  -d '{"count": 1}' | jq .
```

---

## NeoRV32 Bootloader Support (TODO)

For standalone operation without J-Link:

```
Bootloader Mode (LED blinking 2s period):
  → Accepts 8-byte header + binary via UART
  → Send 'e' to execute loaded code
  
Header Format:
  [7:0]   = 0xFF (marker byte)
  [15:8]  = version
  [23:16] = size[7:0]
  [31:24] = size[15:8]
  [...]   = checksum, etc.

Command 'e' → Start execution at loaded address
```

**Implementation needed:** `dbg.flash` with `method: "uart"`

---

## Debug Console Commands (v29)

Current firmware supports:
- `sys` — System info
- `i2c probe/read/write` — I²C bus
- `codec init` — Initialize CS42448
- `gpio dump/read/write` — GPIO control
- `clk on/off` — Clock enable
- `spi diag/flash id/read` — SPI access

**TODO for memory/registers:**
- `md <addr> <count>` — Memory dump
- `mw <addr> <value>` — Memory write
- `regs` — Register dump (if space permits)

---

## Blockers

| Issue | Impact | Workaround |
|-------|--------|------------|
| MCP parameter schemas | Can't pass arguments from OWUI | Direct curl works |
| UART bootloader flash | Not implemented | Use J-Link for now |
| Debug console `md/mw` | Not in v29 firmware | Add to v30 |

---

## Next Steps

1. **Fix MCP parameter schemas** — Enable tool arguments from Open WebUI
2. **Implement UART bootloader flash** — For standalone operation
3. **Add memory commands to firmware** — `md`, `mw`, `regs` in v30
4. **Test everything end-to-end** — Via ai-design-orchestrator in OWUI

---

## Files Updated

- `server.py` — Added abstract debug commands
- `DEBUG-COMMANDS.md` — Command reference
- `ABSTRACT-DEBUG-REPORT.md` — This report
