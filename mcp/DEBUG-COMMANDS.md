# Debug Command Abstractions

> High-level operations that map to multiple implementation methods

## Core Philosophy

The AI says "flash the firmware" — the system decides:
- Is J-Link connected? Use J-Link direct load (fastest)
- Is UART connected to bootloader? Use NeoRV32 UART upload
- Is debug console running? Use `spi flash - program` then reset

The **same abstract command** works regardless of current state.

---

## Abstract Commands

### FLASH — Load firmware and start it

**Intent:** Get compiled code running on the device.

**Methods (auto-selected by state):**

| State | Method | Steps |
|-------|--------|-------|
| J-Link idle | J-Link direct | `loadbin` → `wreg pc 0` → `go` |
| Bootloader (LED blinking) | NeoRV32 UART upload | Send header → Send binary → `e` (execute) |
| Debug console | SPI indirect | `spi flash - program` → `system reset` → boot from flash |

**Parameters:**
- `binary_path`: Path to .bin file (J-Link) or .elf.bin (UART)
- `method`: "auto" (default), "jlink", "uart", "spi"

---

### RESET — Restart the processor

**Intent:** Soft reset to known state.

**Methods:**

| State | Method |
|-------|--------|
| J-Link connected | `r` then `go` |
| Debug console | `system reset` command |
| Bootloader | Already at reset state |

**Parameters:**
- `target_pc`: Where to start (default: 0x00000000)
- `method`: "auto", "jlink", "soft"

---

### RUN — Continue execution

**Intent:** Resume from halt/breakpoint.

**Methods:**

| State | Method |
|-------|--------|
| J-Link halted | `go` |
| Debug console | `run` or `continue` (if implemented) |

---

### HALT/BREAK — Stop execution

**Intent:** Pause at current instruction.

**Methods:**

| State | Method |
|-------|--------|
| J-Link running | `halt` |
| Debug console | Not directly available (use breakpoints) |

---

### STEP — Execute one instruction

**Intent:** Single-step through code.

**Methods:**

| State | Method |
|-------|--------|
| J-Link halted | `step` or `si` |

---

### READ-MEM — Read memory location

**Intent:** Inspect memory/registers.

**Methods:**

| State | Method | Example |
|-------|--------|---------|
| J-Link | `mem` | `mem 0x80000000, 4` |
| Debug console | `md` | `md 0x80000000 4` (if implemented) |
| NeoRV32 native | CSR read | `csrr` instructions |

**Parameters:**
- `address`: Memory address
- `size`: Bytes to read (default: 4)
- `width`: 8, 16, 32 (default: 32)

---

### WRITE-MEM — Write memory location

**Intent:** Patch memory or set registers.

**Methods:**

| State | Method |
|-------|--------|
| J-Link | `w4` (write 32-bit) |
| Debug console | `mw` (memory write, if implemented) |

**Parameters:**
- `address`: Memory address
- `value`: Value to write
- `width`: 8, 16, 32 (default: 32)

---

### READ-REG — Read CPU register

**Intent:** Inspect CPU state.

**Methods:**

| State | Method |
|-------|--------|
| J-Link | `reg` |

**Parameters:**
- `reg`: Register name (pc, sp, ra, a0-a7, s0-s11, t0-t6, etc.)

---

### WRITE-REG — Write CPU register

**Intent:** Modify CPU state.

**Methods:**

| State | Method |
|-------|--------|
| J-Link | `wreg` |

**Parameters:**
- `reg`: Register name
- `value`: Value to write

---

### SET-BREAK — Set breakpoint

**Intent:** Stop at specific address.

**Methods:**

| State | Method |
|-------|--------|
| J-Link | `bp` |

**Parameters:**
- `address`: Breakpoint address

---

### CLEAR-BREAK — Remove breakpoint

**Intent:** Remove specific or all breakpoints.

**Parameters:**
- `address`: Specific address, or "all"

---

### STATUS — Get system state

**Intent:** What's running? Where are we?

**Returns:**
- `processor_state`: running | halted | bootloader | unknown
- `pc`: Program counter (if available)
- `uart_connected`: true | false
- `jlink_connected`: true | false
- `firmware_version`: String (if detectable)

---

## State Detection

The server must auto-detect current state:

```python
def detect_state():
    # Try J-Link first (if available)
    if jlink.probe():
        return State.JLINK_CONNECTED
    
    # Try UART at bootloader baud
    uart.connect(19200)
    uart.send("\n")
    response = uart.read(1.0)
    
    if "NEORV32" in response:
        return State.BOOTLOADER
    
    if ">" in response or "sys" in response:
        return State.DEBUG_CONSOLE
    
    return State.UNKNOWN
```

---

## NeoRV32 Bootloader Protocol

When NeoRV32 is in bootloader mode (LED blinking 2s period):

1. **Send header**: 8 bytes
   - [7:0]   = 0xFF (marker)
   - [15:8]  = 0x01 (version)
   - [23:16] = size[7:0]
   - [31:24] = size[15:8]
   - ... checksum, etc.

2. **Send binary**: Raw .bin data

3. **Execute**: Send 'e' command → starts loaded code

**Reference:** NeoRV32 documentation, `sw/bootloader` source

---

## Implementation Priority

1. **FLASH** (J-Link method) — Already working
2. **STATUS** — Detect current state
3. **RESET** — Soft reset via J-Link
4. **READ-MEM/REG** — Essential for debugging
5. **FLASH** (UART bootloader method) — Standalone operation
6. **STEP/BREAK** — Advanced debugging

---

## Debug Console Commands (v29)

Current firmware implements:
- `sys` — System info
- `i2c probe/read/write` — I²C bus access
- `codec init` — Codec configuration
- `gpio dump/read/write` — GPIO control
- `clk on/off` — Clock enable
- `spi diag/flash id/read` — SPI access

**Not yet implemented (TODO):**
- `md` / `mw` — Memory dump/write
- `run` / `step` — Execution control
- `bp` / `bc` — Breakpoints
- `flash program` — SPI flash programming
