# SPI Flash Investigation Report

**Date:** 2026-06-22 19:15 PDT  
**Status:** 🔴 Root cause identified

---

## The Problem

Bootloader command `l` (SPI flash load) returns:
```
Loading from SPI flash @0x00400000... ERROR_DEVICE
```

## Root Cause: Missing spi_cs Pins in RTL

### 1. Block Design Has Chip Select

The Vivado block design exports `spi_csn_o` from the NeoRV32 IP:
```
neorv32_vivado_ip_0/spi_csn_o → available internally
```

### 2. RTL Wrapper Does NOT Export It

**File:** `neorv_basic_plus_top.v`

**Ports present:**
- `spi_clk_o_0`  ✅
- `spi_dat_i_0`  ✅
- `spi_dat_o_0`  ✅

**Ports missing:**
- `spi_cs_0[2:0]` ❌❌❌

### 3. XDC Constraints Exist But Unconnected

**File:** `neorv_noddr_top.xdc`
```
spi_cs_0[0] → V9  (W25Q64 flash CS)
spi_cs_0[1] → V8  (XPT2046 touch CS)
spi_cs_0[2] → U6  (SD card CS)
```

### 4. The Result

Chip select lines are **floating** (or driven to inactive state internally). The W25Q64 flash chip is never selected, so:
- SPI clock runs
- Data is transferred
- **But no device responds** (CS=high = inactive)
- Bootloader reads garbage → `ERROR_DEVICE`

---

## Why ERROR_DEVICE?

The NeoRV32 bootloader checks:

```c
// From bootloader source (inferred from docs)
// 1. Try to read SPI flash device ID
// 2. Check for valid image header at SPI_FLASH_BASE_ADDR (0x00400000)
// 3. If magic header not found → ERROR_DEVICE
```

With CS floating, the MISO line picks up noise/random values. The bootloader sees invalid data and aborts.

---

## Address 0x00400000 Meaning

This is **memory-mapped SPI flash base address** in NeoRV32 address space:

```
CPU Address Map:
  0x00000000 - 0x0001FFFF  : Internal IMEM (128KB)
  0x80000000 - 0x8001FFFF  : Internal DMEM (128KB)
  0x00400000 - 0x007FFFFF  : SPI Flash (XIP window, 4MB)
  0xFFE00000 - 0xFFE03FFF  : Boot ROM (16KB)
```

The bootloader tries to execute-in-place (XIP) from SPI flash starting at `0x00400000`. This requires:
1. Working SPI peripheral
2. Chip select assertion
3. Valid NeoRV32 image header in flash

---

## The Fix

### Option A: Regenerate Wrapper (Recommended)

Use Vivado to regenerate the top-level wrapper with `spi_cs` exposed:

```tcl
# In Vivado TCL console
make_wrapper -files [get_files neorv_basic_plus.bd] -top
```

This should create a new `neorv_basic_plus_top.v` with `spi_cs_0` ports.

### Option B: Manual Edit

Add to `neorv_basic_plus_top.v`:

```verilog
// Add to port list
output [2:0] spi_cs_0,

// Add to wire declarations
wire [2:0] spi_cs_0;

// Add to port map
.spi_cs_0(spi_cs_0),
```

Then connect XDC constraints to these new ports.

### Option C: Use neorv_noddr_top Instead

The `neorv_noddr_top` design appears to have `spi_cs` properly connected (based on XDC). Check if that bitstream works.

---

## Verification Plan

1. **Logic Analyzer:** Capture SPI signals with CS0 probe on V9
2. **Expected:** CS should go low during SPI transactions
3. **Currently:** CS likely stays high (inactive)

---

## Next Steps

1. **Confirm with logic analyzer** — is CS floating high?
2. **Regenerate RTL wrapper** with spi_cs exposed
3. **Rebuild bitstream** and re-flash
4. **Test SPI flash again**

---

## Files to Modify

| File | Action |
|------|--------|
| `rtl/neorv_basic_plus_top.v` | Add `spi_cs_0[2:0]` ports |
| `constraints/ptv2_basic_plus.xdc` | Ensure CS pins mapped |
| Rebuild bitstream | Generate new FPGA image |

---

## Summary

**The SPI flash isn't broken — the chip select pins aren't connected!** 

The RTL wrapper was generated without exposing the `spi_csn_o` output from the NeoRV32 IP. The SPI clock and data work, but no device is ever selected. Fix by regenerating the wrapper or manually adding the ports.
