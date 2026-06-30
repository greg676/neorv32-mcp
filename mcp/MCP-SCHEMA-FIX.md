# MCP Parameter Schemas Fix

**Date:** 2026-06-22  
**Problem:** `inputSchema={"type": "object", "properties": {}}` is empty  
**Solution:** Add parameter definitions matching function signatures

---

## Current Broken Code

```python
@server.list_tools()
async def list_tools():
    tool_defs = []
    for name, info in TOOLS.items():
        tool_defs.append(Tool(
            name=name,
            description=f"[Tier {info['tier']}] {info['desc']}",
            inputSchema={"type": "object", "properties": {}}  # ❌ EMPTY!
        ))
    return tool_defs
```

---

## Fixed Code

```python
# Tool registry with parameter schemas
TOOLS = {
    # Abstract Debug Commands
    "dbg.write": {
        "fn": dbg_write,
        "tier": 0,
        "desc": "WRITE firmware to RAM via J-Link (temporary, testing)",
        "params": {
            "binary_path": {"type": "string", "description": "Path to .bin file"},
            "address": {"type": "string", "description": "Load address (hex string, default: 0x00000000)"}
        },
        "required": ["binary_path"]
    },
    "dbg.flash": {
        "fn": dbg_flash,
        "tier": 2,
        "desc": "FLASH to SPI (PERMANENT - only after GitHub validation!)",
        "params": {
            "binary_path": {"type": "string", "description": "Path to .bin file"},
            "method": {"type": "string", "enum": ["auto", "jlink-spi", "uart-bootloader"], "description": "Flash method"}
        },
        "required": ["binary_path"]
    },
    "dbg.reset": {
        "fn": dbg_reset,
        "tier": 0,
        "desc": "Soft reset processor",
        "params": {},
        "required": []
    },
    "dbg.status": {
        "fn": dbg_status,
        "tier": 0,
        "desc": "Get debug interface status",
        "params": {},
        "required": []
    },
    "dbg.read_mem": {
        "fn": dbg_read_mem,
        "tier": 0,
        "desc": "Read memory location via J-Link",
        "params": {
            "address": {"type": "string", "description": "Memory address (hex)"},
            "size": {"type": "integer", "description": "Bytes to read", "default": 4}
        },
        "required": ["address"]
    },
    "dbg.read_reg": {
        "fn": dbg_read_reg,
        "tier": 0,
        "desc": "Read CPU register via J-Link",
        "params": {
            "reg": {"type": "string", "description": "Register name (pc, ra, sp, etc.)"}
        },
        "required": ["reg"]
    },
    "dbg.step": {
        "fn": dbg_step,
        "tier": 0,
        "desc": "Single-step via J-Link",
        "params": {
            "count": {"type": "integer", "description": "Number of instructions", "default": 1}
        },
        "required": []
    },
    
    # Tier 0 — Always safe
    "hw.status": {
        "fn": hw_status,
        "tier": 0,
        "desc": "Report overall hardware status",
        "params": {},
        "required": []
    },
    "hw.identify": {
        "fn": hw_identify,
        "tier": 0,
        "desc": "Full target identification",
        "params": {},
        "required": []
    },
    "hw.help": {
        "fn": hw_help,
        "tier": 0,
        "desc": "List all Arty debug terminal commands",
        "params": {},
        "required": []
    },
    "hw.uart_terminal": {
        "fn": hw_uart_terminal,
        "tier": 0,
        "desc": "Send command to Arty debug terminal",
        "params": {
            "command": {"type": "string", "description": "Command string to send"},
            "timeout": {"type": "number", "description": "Timeout in seconds", "default": 1.0}
        },
        "required": ["command"]
    },
    "hw.uart_tail": {
        "fn": hw_uart_tail,
        "tier": 0,
        "desc": "Read recent UART output",
        "params": {
            "lines": {"type": "integer", "description": "Number of lines", "default": 10}
        },
        "required": []
    },
    "hw.system_status": {
        "fn": hw_system_status,
        "tier": 0,
        "desc": "Firmware version, uptime, clocks",
        "params": {},
        "required": []
    },
    "hw.i2c_scan": {
        "fn": hw_i2c_scan,
        "tier": 0,
        "desc": "Scan I²C bus for devices",
        "params": {
            "bus": {"type": "string", "description": "I2C bus number", "default": "0"}
        },
        "required": []
    },
    "hw.i2c_read": {
        "fn": hw_i2c_read,
        "tier": 0,
        "desc": "Read I²C register",
        "params": {
            "device": {"type": "string", "description": "I2C address (hex, e.g., '0x48')"},
            "register": {"type": "string", "description": "Register address (hex)"},
            "width": {"type": "integer", "enum": [8, 16], "description": "Read width", "default": 8}
        },
        "required": ["device", "register"]
    },
    "hw.i2c_dump": {
        "fn": hw_i2c_dump,
        "tier": 0,
        "desc": "Dump all registers for I²C device",
        "params": {
            "device": {"type": "string", "description": "I2C address (hex, e.g., '0x48')"},
            "start": {"type": "string", "description": "Start register (hex)", "default": "0x00"},
            "end": {"type": "string", "description": "End register (hex)", "default": "0x20"}
        },
        "required": ["device"]
    },
    "hw.codec_status": {
        "fn": hw_codec_status,
        "tier": 0,
        "desc": "Codec status summary",
        "params": {},
        "required": []
    },
    "hw.codec_dump_registers": {
        "fn": hw_codec_dump_registers,
        "tier": 0,
        "desc": "Dump all codec registers",
        "params": {},
        "required": []
    },
    "hw.codec_diff_known_good": {
        "fn": hw_codec_diff_known_good,
        "tier": 0,
        "desc": "Diff live codec vs known-good",
        "params": {},
        "required": []
    },
    "hw.gpio_read": {
        "fn": hw_gpio_read,
        "tier": 0,
        "desc": "Read GPIO pin state",
        "params": {
            "pin": {"type": "string", "description": "Pin name or number"}
        },
        "required": ["pin"]
    },
    "hw.gpio_status": {
        "fn": hw_gpio_status,
        "tier": 0,
        "desc": "Read all GPIO states",
        "params": {},
        "required": []
    },
    "hw.spi_read": {
        "fn": hw_spi_read,
        "tier": 0,
        "desc": "Read SPI register",
        "params": {
            "device": {"type": "string", "description": "SPI device name"},
            "register": {"type": "string", "description": "Register address"}
        },
        "required": ["device", "register"]
    },
    "hw.spi_status": {
        "fn": hw_spi_status,
        "tier": 0,
        "desc": "SPI device status",
        "params": {
            "device": {"type": "string", "description": "SPI device name", "default": ""}
        },
        "required": []
    },
    "hw.dma_status": {
        "fn": hw_dma_status,
        "tier": 0,
        "desc": "DMA engine status",
        "params": {},
        "required": []
    },
    "hw.tdm_status": {
        "fn": hw_tdm_status,
        "tier": 0,
        "desc": "TDM link status",
        "params": {},
        "required": []
    },
    "hw.emergency_stop": {
        "fn": hw_emergency_stop,
        "tier": 0,
        "desc": "EMERGENCY — halt CPU, disable outputs",
        "params": {},
        "required": []
    },
    
    # Tier 1 — Confirmation required
    "hw.enable_debug_mode": {
        "fn": hw_enable_debug_mode,
        "tier": 1,
        "desc": "Enable DEBUG_MODE (controlled mutations)",
        "params": {},
        "required": []
    },
    "hw.i2c_write": {
        "fn": hw_i2c_write,
        "tier": 1,
        "desc": "Write I²C register",
        "params": {
            "device": {"type": "string", "description": "I2C address (hex)"},
            "register": {"type": "string", "description": "Register address (hex)"},
            "value": {"type": "string", "description": "Value to write (hex)"},
            "width": {"type": "integer", "enum": [8, 16], "description": "Write width", "default": 8}
        },
        "required": ["device", "register", "value"]
    },
    "hw.codec_apply_known_good": {
        "fn": hw_codec_apply_known_good_config,
        "tier": 1,
        "desc": "Apply known-good codec config",
        "params": {},
        "required": []
    },
    "hw.gpio_write": {
        "fn": hw_gpio_write,
        "tier": 1,
        "desc": "Write GPIO pin",
        "params": {
            "pin": {"type": "string", "description": "Pin name or number"},
            "value": {"type": "integer", "enum": [0, 1], "description": "Value to write"}
        },
        "required": ["pin", "value"]
    },
    "hw.system_reset": {
        "fn": hw_system_reset,
        "tier": 1,
        "desc": "Soft reset the board",
        "params": {},
        "required": []
    },
    "hw.run_smoke_test": {
        "fn": hw_run_smoke_test,
        "tier": 1,
        "desc": "Run named hardware smoke test",
        "params": {
            "test_name": {"type": "string", "description": "Name of test to run"}
        },
        "required": ["test_name"]
    },
    
    # Tier 2 — Explicit unlock required
    "hw.unlock_dangerous": {
        "fn": hw_unlock_dangerous,
        "tier": 2,
        "desc": "Enable DANGEROUS_MODE (flash, program)",
        "params": {},
        "required": []
    },
    "hw.spi_write": {
        "fn": hw_spi_write,
        "tier": 2,
        "desc": "Write SPI register",
        "params": {
            "device": {"type": "string", "description": "SPI device name"},
            "register": {"type": "string", "description": "Register address"},
            "value": {"type": "string", "description": "Value to write (hex)"}
        },
        "required": ["device", "register", "value"]
    },
}

# Then in list_tools():
@server.list_tools()
async def list_tools():
    tool_defs = []
    for name, info in TOOLS.items():
        schema = {
            "type": "object",
            "properties": info.get("params", {}),
            "required": info.get("required", [])
        }
        tool_defs.append(Tool(
            name=name,
            description=f"[Tier {info['tier']}] {info['desc']}",
            inputSchema=schema
        ))
    return tool_defs
```

---

## Key Changes

1. **TOOLS dict now includes:**
   - `params`: JSON Schema for parameters
   - `required`: List of required parameter names

2. **Parameter types:**
   - `"string"` for text/hex values
   - `"integer"` for numbers
   - `"number"` for floats
   - `"enum"` for constrained choices
   - `"default"` for optional values

3. **list_tools() builds schema dynamically** from TOOLS registry

---

## Testing

```bash
# Should now work with parameters
curl -X POST http://127.0.0.1:8200/hardware-debug/dbg.write \
  -d '{"binary_path": "/path/to/file.bin", "address": "0x00000000"}'

# Schema should appear in OpenAPI
curl http://127.0.0.1:8200/hardware-debug/openapi.json | jq '.paths."/dbg.write".post.requestBody'
```

---

## Migration Notes

- Existing no-arg tools work unchanged (empty params)
- Functions must accept kwargs or be wrapped
- Parameter names must match function argument names
