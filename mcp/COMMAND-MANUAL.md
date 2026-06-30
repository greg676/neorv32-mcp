# 🛠️ MCP Hardware Debug v3 — Command Manual

**Server:** `mcp/hardware-debug/server.py`
**Profile:** `profiles/neorv_basic_plus.json`
**Endpoint:** `http://localhost:8200/hardware-debug/`
**Date:** 2026-06-29

---

## 🧠 THE BIG PICTURE

```
┌──────────────────────────────────────────────────────┐
│                  YOUR FPGA BOARD                      │
│                                                      │
│  🧠 NeoRV32 RISC-V soft CPU (in FPGA fabric)         │
│     └─ UART console at /dev/ttyUSB0 (19200 baud)      │
│     └─ Two states: BOOTLOADER and FIRMWARE            │
│     └─ Server manages state automatically             │
│                                                      │
│  💾 SPI Flash (W25Q64, CS V9)                        │
│     └─ Holds the firmware (NeoRV32 program)           │
│     └─ Written by bootloader 's' command over UART    │
│     └─ Survives power loss ✅                         │
│                                                      │
│  💾 FPGA Config Flash (dedicated chip)               │
│     └─ Holds the bitstream (FPGA "hardware design")  │
│     └─ Written ONLY by Alchitry Loader (manual)       │
│     └─ Survives power loss ✅                         │
│                                                      │
│  🔌 PicoDualProbe (CMSIS-DAP, not yet integrated)    │
│     └─ SWD + JTAG validated Jun 28 2026              │
│     └─ Can read PC/registers, load .elf, reset        │
│     └─ Future: integrate into MCP server             │
└──────────────────────────────────────────────────────┘
```

**The golden rule:** Bitstream → Alchitry Loader (manual). Firmware → Bootloader UART (MCP server). Never mix them up.

---

## 📋 9 TOOLS

### `hw.help`
Returns a structured guide: states, tools, firmware commands, workflow.
No arguments. No hardware access. Call this first.

### `hw.status`
Full interrogation. Round-trips firmware → bootloader → firmware.
Returns: bootloader_info (HWV/CLK/MISA/SOC), sys (clk/mem/ISA), id (USERCODE/platform/fpga), firmware_commands.
No arguments.

### `hw.uart_terminal`
Send a command to the firmware debug console. Auto-switches to firmware if in bootloader.
**Arguments:** `command` (string, required)
**Firmware commands:**
- `sys` — clock, IMEM, DMEM, MISA
- `id` — USERCODE, platform, FPGA, bitstream, firmware version
- `i2c scan` — scan I2C bus
- `codec status` — CS42448 status
- `codec regs` — dump codec registers
- `gpio status` — read all GPIO
- `spi status` — SPI flash ID
- `exit` — return to bootloader (server handles internally)
- `help` — command list

### `hw.uart_debug`
Send raw bytes to UART. No state management. Listens 0.5s minimum, waits for prompt (up to 10s).
**Arguments:** `char` (string, default `\r`)
Returns `timed_out: true` if no prompt seen within 10s.

### `hw.load_elf`
Upload binary to RAM and execute. Temporary — gone on reset. Safe.
**Arguments:** `binary_path` (string, required)
If binary crashes: reset → bootloader → auto-loads firmware from flash.

### `hw.flash_elf`
Write verified binary to SPI flash. Permanent.
**Arguments:** `binary_path` (string, required)
**GATE:** requires prior `hw.load_elf` of the SAME file (SHA-256 match). Test in RAM first.
Returns to firmware after flashing.

### `hw.recover`
Full recovery: flash known-good recovery firmware → return to firmware.
No arguments. Use after a bad flash bricks the board.

### `hw.fw_file`
Report or update recovery firmware path/size/hash.
**Arguments:** `path` (string, optional — updates recovery firmware if given)

### `hw.emergency_stop`
Halt CPU and close UART. Emergency only.
No arguments.

---

## 🔄 BOOTLOADER PROTOCOL

```
FIRMWARE → BOOTLOADER:
  1. Send "exit\r"        (firmware command)
  2. Wait 200ms           (bootloader starts, countdown begins)
  3. Send "\r"            (abort the 8-sec auto-boot countdown)
  4. Verify "CMD:>"       (confirmed in bootloader)

BOOTLOADER → FIRMWARE:
  1. Send 'l'             (load flash → RAM, single char no CR)
  2. Send 'e'             (execute from RAM, single char no CR)
  3. Wait 2s              (firmware boots)
  4. Verify "debug console" banner

Bootloader commands (single char, NO CR):
  u = upload binary to RAM
  s = write RAM to flash (permanent)
  l = load from flash to RAM
  e = execute from RAM
  y = confirm (after 's')
  h = help
  i = system info (HWV, CLK, MISA, SOC, MISC)
```

---

## 🔧 TYPICAL WORKFLOW

### Test new firmware (safe, temporary):
```
1. hw.status                          — check board state
2. hw.load_elf "/path/to/new.bin"     — upload to RAM + execute
3. hw.uart_terminal "sys"             — verify it works
4. If it crashes: reset → board auto-loads old firmware from flash
```

### Flash new firmware (permanent):
```
1. hw.load_elf "/path/to/new.bin"     — test in RAM first
2. hw.uart_terminal "sys"             — verify it works
3. hw.flash_elf "/path/to/new.bin"    — write to flash (SHA-256 must match step 1)
4. Board returns to firmware automatically
```

### Recover from bad flash:
```
1. hw.recover                         — flash known-good recovery firmware
2. Board returns to firmware, ready for another try
```

### Update recovery firmware:
```
1. hw.fw_file "/path/to/new_recovery.bin"  — point recovery at new build
2. hw.recover                              — flash it
```

---

## 🆘 EMERGENCY

If the board is completely locked (no UART response):
- **With probe (future):** reset via PicoDualProbe, then `hw.recover`
- **Without probe:** hard reset or power cycle, then `hw.recover`
- **Last resort:** `hw.emergency_stop` then power cycle

---

## ❌ WHAT'S NOT HERE (removed from v2)

- ~~J-Link~~ — bricked Jun 27, replaced by PicoDualProbe
- ~~RTT~~ — was J-Link only
- ~~Vivado hw_manager~~ — manual, not via MCP
- ~~39 tools / 3 tiers~~ — now 9 tools, safety is internal
- ~~hw.identify, hw.i2c_scan, hw.codec_status, etc.~~ — use `hw.uart_terminal "id"`, `hw.uart_terminal "i2c scan"`, `hw.uart_terminal "codec status"` instead