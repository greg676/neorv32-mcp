# NeoRV32 MCP Server

*Give AI agents a hardware debugger. Safely.*

[![MCP](https://img.shields.io/badge/protocol-MCP-purple)](https://modelcontextprotocol.io) [![Tools](https://img.shields.io/badge/tools-15-orange)](./mcp) [![Platform](https://img.shields.io/badge/platform-NeoRV32_Pt_V2-green)](https://github.com/greg676/vivado_neorv32) [![Probe](https://img.shields.io/badge/debug_probe-PicoDualProbe-yellow)](https://github.com/greg676/PicoDualProbe)

---

You've got a RISC-V soft core running on an FPGA. You want an AI agent to help you debug it. But you don't want the agent sending raw bytes to `/dev/ttyUSB0` and bricking your board.

**This is the bridge.** Two MCP servers, 15 tools, a safety state machine, and a recovery system. The agent says `hw.status` — the server does the UART round-trip through bootloader and back. The agent says `dbg.halt` — the server talks OpenOCD telnet, halts the CPU, reads the PC. The agent never touches raw hardware.

```
AI Agent (OWUI / VS Code / Cursor)
        │  "hw.status"
        ▼
┌───────────────────┐    ┌──────────────────┐
│  hw.* (9 tools)   │    │  dbg.* (6 tools)  │
│  UART → /dev/tty  │    │  JTAG → :4444     │
└───────┬───────────┘    └──────┬───────────┘
        │                       │
        └───────────┬───────────┘
                    ▼
        NeoRV32 on Alchitry Pt V2
```

## The Safety Model

The server owns the hardware state machine. The agent doesn't.

```
FIRMWARE ──exit\r──▶ BOOTLOADER ──l+e──▶ FIRMWARE
   ▲                    │                    │
   │                    ▼                    │
   │              flash/recover              │
   └────────────────────────────────────────┘
```

- **`hw.flash_elf`** requires prior `hw.load_elf` of the SAME file (SHA-256 match). No blind flashing.
- **`hw.recover`** always works — flashes a known-good image, returns to firmware.
- **State detection** checks the TAIL of UART responses, not the HEAD. No stale buffer false positives.
- **UART sharing** — `hw.release` hands the port back cleanly. No `fuser` fights with screen or the Alchitry IDE.

## Tools

### Board Control (`hw.*`) — 9 tools over UART

| Tool | Does |
|------|------|
| `hw.status` | Full interrogation: firmware → bootloader → firmware. Returns clock, memory, ISA, firmware version. |
| `hw.uart_terminal` | Send a command to the debug console. Auto-switches to firmware if in bootloader. |
| `hw.uart_debug` | Raw bytes. Listens for prompt. Reports `timed_out` if no response. |
| `hw.load_elf` | Upload binary to RAM, execute. Temporary — gone on reset. Safe for testing. |
| `hw.flash_elf` | Write to SPI flash. **Gated:** requires prior `load_elf` of same file. |
| `hw.recover` | Flash known-good recovery image. Always works. |
| `hw.fw_file` | Report or update recovery firmware path. |
| `hw.release` | Release UART for other tools. |
| `hw.help` | Structured guide for the LLM. |

### CPU Debug (`dbg.*`) — 6 tools over JTAG

| Tool | Does |
|------|------|
| `dbg.status` | Is CPU halted? What's PC? |
| `dbg.halt` | Halt the CPU. |
| `dbg.resume` | Resume execution. |
| `dbg.read_reg` | Read any register (pc, sp, ra, etc.). |
| `dbg.read_mem` | Read memory words. |
| `dbg.write_mem` | Write one word. |

## 30-Second Start

```bash
git clone https://github.com/greg676/neorv32-mcp.git
cd neorv32-mcp

# Start the MCPO bridge (serves both servers)
cd /path/to/ai-design-studio/mcp-servers
./run-hardware-mcp.sh

# Test it
curl -s http://localhost:8200/hardware-debug/openapi.json | python3 -m json.tool
```

## Typical Session

```
Agent: hw.status
  → clk:100MHz, IMEM:128KB, DMEM:128KB, ISA:40801100, USERCODE:00002900

Agent: hw.uart_terminal "codec status"
  → CS42448 at 0x48, TDM mode, 6-in/8-out

Agent: hw.load_elf "new_firmware.bin"
  → Uploaded 128768 bytes. Executing from RAM.

Agent: hw.uart_terminal "sys"
  → Firmware v0.31 running. All tests pass.

Agent: hw.flash_elf "new_firmware.bin"
  → SHA-256 match confirmed. Flashed to SPI. Done.
```

## Recovery

Bad flash? Board won't boot?

```
Agent: hw.recover
  → Entering bootloader... OK
  → Flashing recovery firmware (128768 bytes, SHA-256 verified)... OK
  → Booting firmware... "debug console rev0" detected.
  → Recovery complete.
```

No manual intervention. No JTAG dongle. No panic.

## Companion Projects

| Project | What |
|---------|------|
| **[NeoRV32 on Alchitry Pt V2](https://github.com/greg676/vivado_neorv32)** | The hardware this server controls |
| **[PicoDualProbe](https://github.com/greg676/PicoDualProbe)** | $5 debug probe that powers the `dbg.*` tools |

MIT License
