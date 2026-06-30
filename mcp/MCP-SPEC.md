# MCP Server Specification — The Universal Bridge

**Version:** 2.0  
**Date:** 2026-06-27  
**Author:** GodBot (for Claw)

---

## Vision

One MCP server toolset that connects any AI code agent (OWUI, VS Code Copilot, OpenCode, Cursor) to the hardware and code infrastructure — safely, curated, and with inference-based validation.

**Three development options, one bridge:**

| Option | Agent host | Code execution | MCP role |
|---|---|---|---|
| **VS Code + Copilot** | VS Code | Host (R7) | Hardware spec handoff, code validation, git curation |
| **OWUI + local LLM** | OWUI (Docker) | Via MCP → host | Remote code work from iPhone, inference checks before execution |
| **OpenCode / Cursor** | External tool | Host or container | Same MCP toolset, same safety tiers |

The MCP server is the **single source of truth** for what the agent can do. It doesn't matter which code system connects — the tools, safety tiers, and hardware spec are the same.

---

## Architecture

```
┌─────────────┐  ┌──────────────┐  ┌──────────────┐
│   OWUI      │  │  VS Code     │  │  OpenCode    │
│  (Docker)   │  │  Copilot     │  │  / Cursor    │
│  iPhone →   │  │  Desktop →   │  │  Desktop →   │
└──────┬──────┘  └──────┬───────┘  └──────┬───────┘
       │                │                  │
       └────────────────┼──────────────────┘
                        │
                   MCPO :8200
                        │
         ┌──────────────┼──────────────────┐
         │              │                  │
  ┌──────▼──────┐ ┌────▼─────┐  ┌────────▼────────┐
  │ R7 Filesystem│ │ GitHub  │  │ Hardware Debug   │
  │ MCP (14 ep)  │ │ MCP(26) │  │ MCP (47 ep)      │
  │ read-only    │ │ curated │  │ tiered safety    │
  └─────────────┘ └─────────┘  └──────────────────┘
                                      │
                               ┌──────▼──────┐
                               │ Inference   │
                               │ Safety Layer│
                               │ (Ollama)    │
                               └─────────────┘
```

---

## Current State (2026-06-27)

### MCP Servers Running

| Server | MCPO Path | Endpoints | Status |
|---|---|---|---|
| R7 Filesystem | `/r7-filesystem` | 14 | ✅ Running |
| GitHub Project | `/github-project` | 26 | ✅ Running |
| Browser Puppeteer | `/browser-puppeteer` | 7 | ✅ Running |
| Hardware Debug | `/hardware-debug` | 47 | ✅ Running |

All 4 configured in OWUI admin → Tool Servers, all enabled.
All reachable from OWUI via `host.docker.internal:8200`.
All reachable from VS Code via `localhost:8200`.

### Hardware Debug MCP — Existing Tool Tiers

**Tier 0 — Always safe (read-only, no side effects):**
- `hw.status`, `hw.identify`, `hw.help`
- `hw.uart_terminal`, `hw.uart_tail`
- `hw.system_status`, `hw.i2c_scan`, `hw.i2c_read`, `hw.i2c_dump`
- `hw.codec_status`, `hw.codec_dump_registers`, `hw.codec_diff_known_good`
- `hw.gpio_read`, `hw.gpio_status`, `hw.spi_read`, `hw.spi_status`
- `hw.dma_status`, `hw.tdm_status`
- `hw.rtt.status`, `hw.rtt.terminal`, `hw.rtt.read`
- `hw.identity`, `hw.list_profiles`, `hw.load_profile`
- `hw.detect_interfaces`, `hw.auto_discover`, `hw.verify_artifacts`
- `dbg.status`, `dbg.read_mem`, `dbg.read_reg`, `dbg.step`
- `hw.emergency_stop`

**Tier 1 — Confirmation required (controlled mutations):**
- `hw.enable_debug_mode`
- `hw.i2c_write`, `hw.codec_apply_known_good`
- `hw.gpio_write`, `hw.system_reset`
- `hw.run_smoke_test`
- `hw.stamp_hashes`

**Tier 2 — Explicit unlock required (permanent/flash):**
- `hw.unlock_dangerous`
- `hw.spi_write`
- `dbg.write` (RAM), `dbg.flash` (SPI flash)
- `dbg.write_fpga` (FPGA RAM), `dbg.flash_fpga` (config flash)
- `dbg.boot_firmware`, `dbg.reset`

---

## What's Missing — New Tool Palettes to Build

### Palette 1: Hardware Spec Handoff (NEW)

**Purpose:** Give any code agent everything it needs to write firmware/software for the hardware — without touching the device.

Tools:
```
spec.memory_map        → AXI address map, peripherals, register blocks
spec.register_map      → Per-device register definitions (offsets, bits, reset values)
spec.pin_map           → FPGA pin constraints, GPIO bit mappings
spec.clock_tree        → Clock wizard config, frequencies, domains
spec.interrupt_map     → IRQ routing, priorities
spec.dma_channels      → DMA descriptor layout, buffer addresses
spec.codec_config      → CS42448 register sequence for bringup
spec.boot_sequence     → Init order, dependency chain
spec.build_artifacts   → Paths to .bit, .elf, .hwh, .xsa with hashes
spec.datasheet_ref     → Key datasheet excerpts (register tables, timing)
```

**Data source:** Parsed from `.hwh` files, profile JSONs, and the knowledge collections. No hardware access needed — pure data retrieval.

**Safety:** Tier 0 (read-only data).

### Palette 2: Code Validation (NEW)

**Purpose:** Before code is executed or loaded to hardware, run it through inference-based safety checks.

Tools:
```
code.validate          → Submit code snippet, get safety analysis
code.lint              → Run language-specific linter (gcc, clang, verilator)
code.simulate          → Run testbench in simulation (if available)
code.diff              → Show what changed vs last known-good
code.hash              → SHA-256 of code artifact (for provenance)
```

**Inference layer:** `code.validate` calls a local Ollama model (qwen3.6:27b or gpt-oss:20b) with the code + hardware spec context. The model checks for:
- Destructive operations (writing to flash, erasing memory)
- Wrong register addresses (compares against spec.memory_map)
- Missing safety checks (e.g., codec not initialized before use)
- Known anti-patterns (from lessons-learned files)

**Safety:** Tier 0 for `code.lint`, `code.diff`, `code.hash`. Tier 1 for `code.validate` (calls inference). Tier 2 for `code.simulate` (may execute).

### Palette 3: Git/Forgejo Curation (NEW)

**Purpose:** Tightly curated git operations — not open-ended shell access.

Tools:
```
git.status             → Show working tree status (specific repo)
git.diff               → Show staged/unstaged changes
git.stage              → Stage specific files (not git add -A)
git.commit             → Commit with message (curated, one change at a time)
git.push               → Push to Forgejo (specific branch)
git.log                → Recent commit history
git.branch_list        → List branches
git.branch_create      → Create a feature branch
```

**Curation rules:**
- No `git add -A` — must stage specific files
- No force push
- No push to main without explicit confirmation
- Commit messages must follow convention: `<type>: <description>`
- All operations audited to `audit/git-audit.jsonl`

**Safety:** Tier 0 for read operations (status, diff, log, branch_list). Tier 1 for mutations (stage, commit, branch_create). Tier 2 for push.

### Palette 4: Filesystem Access (EXISTING — review needed)

**Current R7 Filesystem MCP:** 14 endpoints, read-only.

**Review needed:**
- What paths are exposed? Should be limited to project dirs
- Is write access needed? If so, only to safe paths (not system files)
- Should it support creating/editing files for code work?

**Proposed changes:**
- Keep read-only for system paths (`/etc`, `/var`, `/usr`)
- Allow write to project paths: `/mnt/data-1tb/ai-design-studio/`, `~/Desktop/designs/`
- Add `fs.write_file` (Tier 1), `fs.create_dir` (Tier 1)
- Add `fs.watch` (Tier 0) — monitor file changes in real-time

---

## Safety Model

### Tier System (existing, extended)

| Tier | Description | OWUI | VS Code | OpenCode |
|---|---|---|---|---|
| 0 | Read-only, no side effects | ✅ Auto-allowed | ✅ Auto-allowed | ✅ Auto-allowed |
| 1 | Controlled mutations (needs confirmation) | ⚠️ Confirm via UI | ⚠️ Confirm via prompt | ⚠️ Confirm via prompt |
| 2 | Permanent/flash (explicit unlock) | 🔒 Blocked by default | 🔒 Blocked by default | 🔒 Blocked by default |

### Inference Safety Layer (NEW)

Before any Tier 1+ operation that involves code or hardware:
1. MCP server assembles context: the operation + hardware spec + code snippet
2. Calls local Ollama model (`qwen3.6:27b` or `gpt-oss:20b`)
3. Model returns: `{ "verdict": "GO"|"CAUTION"|"STOP", "reasons": [...] }`
4. If STOP → operation blocked, reasons returned to agent
5. If CAUTION → agent warned, must explicitly confirm
6. If GO → operation proceeds

**This is the same pattern as the OpenClaw critic protocol** — just embedded in the MCP server so any code agent gets the safety check, not just OpenClaw agents.

### Audit Trail

All operations logged to:
- `/mnt/data-1tb/ai-design-studio/audit/audit.jsonl` (hardware)
- `/mnt/data-1tb/ai-design-studio/audit/git-audit.jsonl` (git)
- `/mnt/data-1tb/ai-design-studio/audit/code-audit.jsonl` (code validation)

Each entry: timestamp, tool name, tier, caller (OWUI/VSCode/OpenCode), arguments, result, inference verdict.

---

## OWUI Integration

### Model → MCP Tool Mapping

Each OWUI custom model can have specific MCP tool palettes enabled:

| Model | Base | Hardware Debug | Spec Handoff | Code Validation | Git Curation | Filesystem |
|---|---|---|---|---|---|---|
| Second Brain Keeper | qwen3.6:27b-r7 | ❌ | ✅ (research) | ❌ | ❌ | ✅ read |
| AI Design Orchestrator | deepseek-v4-pro:cloud | ✅ Tier 0-1 | ✅ | ✅ | ✅ Tier 0-1 | ✅ read |
| GodBot Critic | deepseek-v4-pro:cloud | ❌ | ✅ | ✅ (inference) | ❌ | ❌ |
| Claws Assistant | qwen3.6:27b-r7 | ✅ Tier 0 | ✅ | ❌ | ❌ | ✅ read |

**Second Brain Keeper** becomes a research subagent — it can read the hardware spec and knowledge collections, but can't touch hardware or code. A code agent (Orchestrator) can query it for context.

### Remote Access (iPhone)

OWUI is accessible via Tailscale:
- `https://claw-studio.tail708254.ts.net` (tailnet)
- `https://claw-studio.tail708254.ts.net:8445` (Funnel, public)

From iPhone → OWUI → MCP server → R7 hardware/filesystem.

**Safety on mobile:** Tier 2 operations blocked by default. Tier 1 requires UI confirmation. Inference safety layer always active.

---

## Implementation Plan

### Phase 1: Spec Handoff Palette (highest value, lowest risk)
- [ ] Create `spec/` module in hardware-debug MCP server
- [ ] Implement `spec.memory_map` — parse `.hwh` files
- [ ] Implement `spec.register_map` — from profile JSONs + datasheets
- [ ] Implement `spec.pin_map` — from XDC constraints
- [ ] Implement `spec.clock_tree` — from clk_wiz config
- [ ] Implement `spec.build_artifacts` — scan deployment dirs, hash files
- [ ] Test from OWUI: ask Orchestrator to retrieve full hardware spec

### Phase 2: Code Validation Palette
- [ ] Implement `code.validate` — Ollama inference call
- [ ] Implement `code.lint` — shell out to gcc/clang/verilator
- [ ] Implement `code.diff` — git diff wrapper
- [ ] Implement `code.hash` — SHA-256
- [ ] Wire inference safety layer into Tier 1+ operations
- [ ] Test: submit code with known bug, verify inference catches it

### Phase 3: Git Curation Palette
- [ ] Implement `git.*` tools with file-level staging
- [ ] Add audit logging
- [ ] Test curated push workflow: one change at a time to Forgejo

### Phase 4: Filesystem Review
- [ ] Audit current R7 Filesystem MCP paths
- [ ] Add write support for project dirs (Tier 1)
- [ ] Add `fs.watch` for real-time file monitoring

### Phase 5: OWUI Model Wiring
- [ ] Enable correct MCP tool palettes per model
- [ ] Test each model can only access its assigned palettes
- [ ] Test iPhone remote workflow end-to-end

---

## Key Principles

1. **The MCP server is the bridge.** Any code system that speaks MCP can connect. No lock-in to VS Code or OWUI.
2. **Safety by tiers.** Read operations are free. Mutations need confirmation. Permanent operations need explicit unlock.
3. **Inference before execution.** Code is checked by a local LLM before it touches hardware. The agent never bypasses this.
4. **Curated, not open-ended.** Git operations are file-level, not `git add -A`. Filesystem writes are path-restricted. No raw shell.
5. **Hardware spec is data, not access.** An agent can know everything about the hardware (memory map, registers, clocks) without touching it. This is enough to write code.
6. **Audit everything.** Every operation is logged with caller, arguments, result, and inference verdict.
7. **OWUI is for remote/safe work.** VS Code is for deep development. Both use the same MCP tools. The agent's capabilities are defined by which palettes are enabled, not which code system it runs in.