# Device Identification Scheme

**Date:** 2026-06-22  
**Purpose:** Unambiguous identification of hardware/firmware combinations

---

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│  DEVICE IDENTITY                                            │
├─────────────────────────────────────────────────────────────┤
│  Hardware Platform  │  FPGA Design        │  Firmware        │
│  ─────────────────  │  ─────────────      │  ─────────       │
│  Alchitry Pt V2     │  neorv_basic_plus   │  v29_debug_cli   │
│  (XC7A100T)         │  (DDR3 + SPI + I2C) │  (19200 baud)    │
└─────────────────────────────────────────────────────────────┘
```

---

## Identification Methods

### 1. UART Firmware Identity (via `sys` command)

**Current:**
```
> sys
clk:100000000 IMEM:131072 DMEM:131072
```

**Enhanced:**
```
> sys
HW:alchitry-ptv2-v1
FW:debug-console-v29
CLK:100000000
IMEM:131072 DMEM:131072
BUILD:2026-06-22T19:15:00Z
```

### 2. J-Link Device Identity (via DTM)

**RISC-V DTM register read:**
- `dtmcs` — DTM control/status
- `dmi` — Debug Module Interface
- Can read `hartinfo` to identify processor

**Custom ID via GPIO:**
- Use unused GPIO bits to encode board revision
- Or add custom CSR to NeoRV32

### 3. FPGA Design Identity (via bitstream)

**In Vivado:** Add USERCODE or DNA_PORT read:
```tcl
# Read FPGA Device DNA (unique per chip)
set dna [get_property DNA [current_hw_device]]
```

**In firmware:** Read and report:
```c
// Add to cmd_sys()
uint32_t dna_low = neorv32_cfu_read(0);  // Custom instruction
uint32_t dna_high = neorv32_cfu_read(1);
neorv32_uart0_printf("DNA:%08X%08X\n", dna_high, dna_low);
```

---

## Implementation Plan

### Phase 1: Firmware Enhancement (v30)

Add to `cmd_sys()`:
```c
// Hardcoded platform identifier
#define PLATFORM_ID     "alchitry-ptv2-v1"
#define FIRMWARE_ID     "debug-console-v30"
#define BUILD_TIMESTAMP __DATE__ " " __TIME__

static void cmd_sys(void) {
    neorv32_uart0_printf("platform:%s\n", PLATFORM_ID);
    neorv32_uart0_printf("firmware:%s\n", FIRMWARE_ID);
    neorv32_uart0_printf("clk:%u\n", neorv32_sysinfo_get_clk());
    neorv32_uart0_printf("imem:%u dmem:%u\n", 
        neorv32_sysinfo_get_imemsize(), neorv32_sysinfo_get_dmemsize());
    neorv32_uart0_printf("bootrom:%s\n", neorv32_bootloader_check() ? "yes" : "no");
    
    // Optional: FPGA DNA (if CFU implemented)
    // neorv32_uart0_printf("dna:%08X%08X\n", dna_high, dna_low);
}
```

### Phase 2: MCP Server Enhancement

Add identity tools:
- `hw.identity` — Returns structured device info
- `hw.firmware_version` — Just firmware ID
- `hw.platform_id` — Hardware platform string

### Phase 3: J-Link Identity

Add to `dbg.status()`:
```python
# Try to read RISC-V hart ID
jlink_script = """r
halt
reg hartid
exit
"""
```

---

## Identity Format (JSON)

```json
{
  "device": {
    "platform": "alchitry-ptv2-v1",
    "platform_description": "Alchitry Platinum V2 (XC7A100T-2FGG484I)",
    "fpga_design": "neorv_basic_plus",
    "fpga_design_date": "2026-06-18",
    "bitstream_dna": "4002000001234567890ABCDEF",
    "firmware": {
      "name": "debug-console",
      "version": "v30",
      "build_date": "2026-06-22T19:15:00Z",
      "uart_baud": 19200
    },
    "hardware": {
      "cpu": "neorv32",
      "isa": "RV32IMAC",
      "clock_hz": 100000000,
      "imem_bytes": 131072,
      "dmem_bytes": 131072
    },
    "interfaces": {
      "uart0": true,
      "jtag": true,
      "spi": true,
      "i2c": true,
      "gpio": 7
    }
  },
  "session": {
    "connected_via": "uart",
    "jlink_available": true,
    "uart_port": "/dev/ttyACM0",
    "bootloader_mode": false
  }
}
```

---

## Version Strings

### Platform Versions

| Platform | ID | Description |
|----------|-----|-------------|
| Alchitry Pt V2 | `alchitry-ptv2-v1` | First revision |
| Arty Z7-20 | `arty-z7-20-v1` | Audio Companion Box 1 |
| Custom | `custom-<name>-vN` | User-defined |

### Firmware Versions

| Firmware | ID | Purpose |
|----------|-----|---------|
| Debug Console | `debug-console-v30` | Development/debug |
| Bootloader | `bootloader-v1` | Flash programming only |
| Application | `loom-v0.1` | Production multitrack |

### FPGA Design Versions

| Design | ID | Features |
|--------|-----|----------|
| neorv_basic | `neorv_basic-v1` | Minimal: UART, JTAG |
| neorv_basic_plus | `neorv_basic_plus-v1` | + SPI, I2C, GPIO |
| neorv_ddr | `neorv_ddr-v1` | + DDR3 controller |
| neorv_ddr_codec | `neorv_ddr_codec-v1` | + CS42448 codec |

---

## Backwards Compatibility

Existing `sys` command stays minimal. New command for full identity:

```
> id
platform:alchitry-ptv2-v1
firmware:debug-console-v30
design:neorv_basic_plus
build:2026-06-22T19:15:00Z
dna:400200000123456789ABCDEF
```

MCP server uses `id` if available, falls back to `sys`.

---

## Summary

- **UART**: Firmware reports `platform:` + `firmware:` IDs
- **J-Link**: Can read RISC-V hart ID, add custom ID via GPIO/CFU
- **FPGA**: DNA_PORT provides unique chip identifier
- **MCP**: Structured JSON identity from combined sources

This enables unambiguous device identification across the entire stack.
