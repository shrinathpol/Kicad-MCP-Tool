# KiCad MCP Tool — Comprehensive Development Brief for Gemini Deep Research

> **Purpose of this document:** Provide a complete, honest technical blueprint of our offline-first **KiCad 10 AI Design Assistant (`Kicad-MCP-Tool`)**—covering every implemented feature, architecture decision, MCP tool, engineering guardrail, local AI/LoRA pipeline, UI/KiCad integration, validation result, and current limitation—so **Gemini Deep Research** can propose concrete, state-of-the-art upgrades to advance this tool into a production-grade AI EDA platform.

**Repository:** https://github.com/shrinathpol/Kicad-MCP-Tool  
**Target Platform:** Windows 11, KiCad 10.0.8 (`C:\Program Files\KiCad\10.0`), Python 3.14.6, 24 GB RAM, NVIDIA GeForce GTX 1650 (4 GB VRAM), Ollama (`http://127.0.0.1:11434`).

---

## 1. Project Vision & Core Principles

1. **Offline-First by Default:** Schematic/PCB generation, electrical calculators, symbol/footprint search, ERC/DRC checks, local datasheet retrieval, and local LLM inference run strictly offline on `localhost`. Any future external datasheet, MPN stock/pricing, or online research integration must remain separate and explicitly opt-in.
2. **Zero-Hallucination Deterministic EDA:** Never let an LLM invent pinouts, footprints, or raw coordinates from memory. Every symbol and footprint is resolved against installed KiCad 10 libraries, geometry is enforced deterministically in Python (`100 mil` / `2.54 mm` grid, `90°` orthogonal wires), and every change is verified in a closed loop via `kicad-cli sch erc`, `check_schematic_rules`, `auto_fix_schematic`, and `kicad-cli pcb drc`.
3. **Human-in-the-Loop Safety:** Mutating file operations require user confirmation in the offline chat/UI, and the assistant proactively runs a **6-point pre-design subsystem checklist** plus a **failure-mode & probability risk review** (thermal, battery/BMS, EMI/RF, DFM/DRC, regulatory compliance).
4. **Seamless KiCad Desktop UX:** A lightweight, mobile-style floating **`KiCad AI`** bubble that launches only when KiCad launches, floats over every KiCad window (Project Manager, Schematic Editor, PCB Editor), expands into a full chat & check panel on click, and exits automatically when KiCad closes.

---

## 2. System Architecture & Repository Map

```text
Kicad-MCP-Tool/
├── src/kicad_mcp/
│   ├── server.py            # FastMCP server exposing 26 KiCad 10 tools + ERC/DRC/auto-fix
│   ├── core.py              # Safe workspace paths, PCB starter outline (1 or even 2-32 layers), compliance checklist
│   ├── pcbnew_bridge.py     # Subprocess bridge into KiCad 10's bundled Python (pcbnew API) for footprint placement & net assignment
│   ├── ollama_chat.py       # Loopback-only Ollama chat bridge (kicad-mcp-chat, num_ctx=8192, MUTATING_TOOLS confirmation)
│   ├── ui_panel.py          # Single-window morphing floating "KiCad AI" bubble <-> expandable chat panel + KiCad process watcher
│   └── training.py          # Offline CUDA 4-bit QLoRA trainer (kicad-mcp-train) with --reference-project structured extraction
├── kicad_plugin/
│   ├── kicad_mcp_assistant_plugin.py  # KiCad 10 pcbnew.ActionPlugin (auto-derives workspace/project from open board)
│   └── launch_kicad_with_ai.pyw       # Zero-console launcher opening KiCad 10 + floating AI bubble together (exits on KiCad close)
├── models/
│   └── Modelfile.kicad-offline        # Ollama Modelfile (qwen2.5:0.5b-instruct, num_ctx 8192, strict EDA system prompt)
├── projects/
│   ├── build_ble_speaker_20w.py       # Reproducible end-to-end 80-component reference hardware build script
│   └── ble_speaker_20w/               # Generated A3 schematic, 135x85mm 2-layer PCB, BOM, KiCad project
├── tests/                             # Unit tests (test_core, test_server, test_training, test_ollama_chat, test_ui_panel)
├── AGENTS.md                          # Always-active Antigravity workspace rules
├── KICAD_DESIGN_RULES.md              # Canonical KiCad schematic/PCB rules (ingested into training)
├── PCB_DESIGN_GUIDE.md                # Multilayer 4-layer stackups, 50Ω RF, Li-ion safety, IPC/FCC/CE/WPC-BIS, KiCad Net Classes
├── EDA_AI_FAILURE_MODES_AND_LIBRARY_GUIDE.md  # AI EDA hallucination guardrails, IEEE/IEC symbols, IPC-7351B footprints
├── ANTIGRAVITY_HANDOFF.md             # Session/engineering handoff log
├── .github/copilot-instructions.md    # GitHub Copilot repository knowledge sharing
└── .vscode/mcp.json                   # VS Code Copilot Agent Mode stdio MCP server config
```

---

## 3. Complete MCP Tool Catalog (26 Tools in `src/kicad_mcp/server.py`)

### A. Discovery, Local Knowledge & Compliance (5 Tools)
| Tool | Purpose |
|---|---|
| `get_kicad_status()` | Detects KiCad 10 CLI (`kicad-cli.exe`), bundled Python (`pcbnew`), symbol/footprint libraries, and workspace root. |
| `search_symbols(query, max_results)` | Searches installed KiCad 10 `.kicad_sym` libraries for exact `Library:Symbol` IDs. |
| `search_footprints(query, max_results)` | Searches installed KiCad 10 `.pretty/*.kicad_mod` libraries for exact `Library:Footprint` IDs. |
| `search_kicad_docs(query, max_results)` | Offline full-text search across installed local KiCad documentation (`KICAD_DOC_ROOT`). |
| `search_project_documents(project_name, query, max_results)` | Offline search across project-local text and PDF datasheets (via `pypdf`, returning page numbers). |
| `review_compliance(project_name, target_markets, standards)` | Advisory compliance checklist prompting for product category, target markets (FCC/CE/WPC-BIS), and applicable standards. |

### B. Deterministic Electrical Calculators (4 Tools)
| Tool | Purpose |
|---|---|
| `calculate_ohms_law(voltage_v, current_a, resistance_ohm)` | Solves missing `V`/`I`/`R` and DC power dissipation from any two known values. |
| `calculate_voltage_divider(...)` | Computes loaded divider output voltage, resistor power, and worst-case tolerance bounds. |
| `calculate_led_series_resistor(...)` | Computes LED series resistor rounded up to standard E24 value plus power dissipation. |
| `calculate_rc_lowpass(...)` | Computes RC time constant, `-3 dB` cutoff frequency, and component tolerance bounds. |

### C. Project Setup & Schematic Capture (9 Tools)
| Tool | Purpose |
|---|---|
| `create_project(project_name, width_mm, height_mm, overwrite, copper_layers, paper_size)` | Creates `.kicad_pro`, `.kicad_sch` (`A4`/`A3`/etc.), and starter `.kicad_pcb` (`1` single-sided or even `2`–`32` copper layers). |
| `set_board_constraints(...)` | Writes explicit fabricator DRC minima (`min_clearance`, `min_track_width`, `min_via_diameter`, `min_via_drill`, `min_copper_edge_clearance`) to `.kicad_pro`. |
| `add_component(project_name, lib_id, reference, value, x_mm, y_mm, footprint, rotation)` | Adds a library symbol snapped strictly to the **100 mil (`2.54 mm`)** grid, and runs `_position_passive_text` so passive/screw-terminal Reference & Value text sits horizontally outside symbol bodies (compensating for KiCad's relative property angle on `90°`/`270°` rotated parts). |
| `connect_component_pins(project_name, reference_a, pin_a, reference_b, pin_b)` | Connects pins using strictly **90° orthogonal Manhattan** 1-to-3 segment wires snapped to `2.54 mm`, with standard KiCad stroke `(width 0) (type default)` (`6 mil` / `0.1524 mm`) and automatic duplicate-segment skipping. |
| `attach_power_symbol(project_name, reference, pin_number, power_symbol, offset_x_mm, offset_y_mm)` | Attaches real KiCad global power symbols (`power:GND`, `+3V3`, `+5V`, `+BATT`, `VBUS`, `PWR_FLAG`) on clean orthogonal stubs; includes **BFS wire-graph & stacked-pin deduplication** so merged pins (e.g., `ESP32` `1/15/38/39`, `USB-C` `A1/A12/B1/B12`) automatically share one single symbol. |
| `label_component_pin(project_name, reference, pin_number, label, offset_x_mm, offset_y_mm, rotation)` | Attaches net labels with automatic outward wire stubs (`rotation=180°` extending leftward on left-facing pins, `0°` rightward on right-facing pins) so labels never overwrite IC bodies or pin names. |
| `add_net_label(project_name, label, x_mm, y_mm)` | Places a local net label at exact coordinates. |
| `mark_pin_no_connect(project_name, reference, pin_number)` | Places KiCad no-connect (`X`) flags on intentionally unused pins. |
| `export_bom(project_name, output_name)` | Exports a clean CSV BOM excluding virtual `#PWR`/`#FLG` power symbols. |

### D. PCB Placement, Automated Quality Rules, Self-Healing & Manufacturing (7 Tools)
| Tool | Purpose |
|---|---|
| `place_footprint(project_name, footprint_id, reference, x_mm, y_mm, rotation_degrees)` | Validates 1:1 match against schematic footprint, places the footprint via KiCad 10's `pcbnew` Python bridge at any angle, and assigns schematic netlist nets to pads. |
| `auto_size_board_outline(project_name, margin_mm)` | Fits the `Edge.Cuts` board outline around placed footprints with the requested margin. |
| `check_schematic_rules(project_name)` | Automated ERC-style schematic linter checking 7 rules: `diagonal_wire`, `duplicate_wire`, `non_default_wire_width`, `overlapping_power_symbols` (`< 4.5 mm`), `overlapping_components` (`< 5.0 mm`), `plain_text_power_label`, and `out_of_page_bounds`. |
| `auto_fix_schematic(project_name)` | Closed-loop self-healing tool that automatically removes duplicate wires, orthogonalizes diagonal wires, normalizes wire widths to `(width 0) (type default)`, removes duplicate close `#PWR` symbols, and re-runs `run_erc`. |
| `run_erc(project_name)` | Runs `kicad-cli sch erc --severity-all --exit-code-violations --format json` **plus** `check_schematic_rules`. |
| `run_drc(project_name)` | Runs `kicad-cli pcb drc --schematic-parity --severity-all --exit-code-violations --format json`. |
| `export_manufacturing_files(project_name, output_directory)` | Hard-gated Gerber + Excellon drill export—blocked unless `run_drc` passes cleanly. |

---

## 4. Enforced Engineering Rules & Knowledge Base

All rules are synchronized across **5 layers**—`server.py` (`mcp.instructions`), `AGENTS.md`, `KICAD_DESIGN_RULES.md`, `models/Modelfile.kicad-offline`, and `.github/copilot-instructions.md`—and automatically ingested into `training.py`:

1. **6-Point Pre-Design Checklist Gate:** Power source/BMS/charger + physical power switch; MCU/radio + coding interface (`USB-C UART`/`SWD`, `BOOT`/`RESET`); main functional stage (channels, wattage, DAC, loads); user controls & I/O; protection & stability (fuses, ORing diodes, ESD, Zobel); mechanical/PCB/DRC/regulatory standards.
2. **Schematic Geometry & Clarity:** Strict `100 mil` (`2.54 mm`) grid, `90°` orthogonal Manhattan wires, `(width 0) (type default)` (`6 mil` / `0.1524 mm`), no 4-way junctions, no overlapping text/labels/symbols, single shared `power:*` symbol on stacked/merged pins, and `A3`/extra sheets when needed.
3. **Engineering SMD/THT Package Sizing:** `0603` (logic/signals/3.3V-5V decoupling), `0805` (audio coupling, >=25V/50V snubbers, LEDs), `1206` (10uF-22uF bulk MLCCs, 2.2R Zobel resistors), `SMB`/`SMA` (3A/1A Schottky diodes), `1812` (3A fuses), radial THT (`D8`/`D10`/`D12.5mm` electrolytics).
4. **Multilayer, RF, Battery & Compliance (`PCB_DESIGN_GUIDE.md`):** 4-layer stackups (L1 signals/RF, L2 solid GND without splits, L3 power/GND, L4 low-speed signals, via stitching), `50 Ω` microstrip/CPWG + Pi-matching + all-layer antenna keepouts + crystal guard rings, Li-ion PCM/NTC/IPC-2221 trace widths/thermal vias, IPC-2221/7351/A-610/UL 94V-0/RoHS/FCC/CE/WPC & BIS (India)/IEC 61000-4-2 ESD, KiCad Net Classes (`Default`, `Power`, `RF_50Ohm`, `DiffPair`), and pre-fab Gerber/drill/PCBA verification.
5. **AI EDA Guardrails (`EDA_AI_FAILURE_MODES_AND_LIBRARY_GUIDE.md`):** Separate extraction from generation; verify top-view IPC-7351B land patterns (never bottom-view mirrored), 50-70% windowpane paste on exposed thermal pads, NSMD mask, centroid (SMT) / Pin 1 (THT) origins, IPC-2222 drills, IPC-4761 Type VII thermal vias, and closed-loop ERC/DRC validation.

---

## 5. Offline AI & CUDA QLoRA Training Pipeline

- **Local Ollama Runtime (`kicad-offline`):** Built from `models/Modelfile.kicad-offline` on `qwen2.5:0.5b-instruct` with `num_ctx 8192` (required because 20+ MCP tool schemas exceed Ollama's default 4096 context). Loopback-only (`127.0.0.1:11434`), with zero-arg tool kwarg sanitization and confirmation prompts for `MUTATING_TOOLS`.
- **Offline CUDA 4-Bit QLoRA Trainer (`src/kicad_mcp/training.py`):**
  - Runs strictly offline (`HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`) on **NVIDIA GeForce GTX 1650 (4 GB VRAM)** using `torch 2.11.0+cu128`, `transformers 4.57.6`, `peft 0.22.0`, `bitsandbytes 0.50.2`, `use_reentrant=False`, `enable_input_require_grads()`, `r=4`, `lora_alpha=8`, `fp16=True`, `paged_adamw_8bit`.
  - **Structured Reference Project Extractor (`--reference-project`):** Parses local KiCad projects (`README.md`, `*.kicad_sch` excluding `lib_symbols` bloat, `*.kicad_pcb`, `*.kicad_pro` rules, `*.rpt` ERC/DRC logs, and `*BOM*.csv`) into compact engineering summaries while keeping huge PDF datasheets in retrieval (`search_project_documents`).
  - **Latest Verified Training Run:** Trained on `Qwen2.5-0.5B-Instruct` (`models/kicad-adapter`, `25` steps, `271.64s`, `train_loss: 3.7873`, `82` training texts covering all 3 engineering guides, MCP tool docs, and 2 real reference boards: `STM32L0-ESP32-Breakout-Board-master` and `ESP32-WROOM-Development-Board-main`).
  - **Honest Architectural Note:** Currently, `models/kicad-adapter` is a PEFT/Transformers LoRA adapter, while Ollama `kicad-offline` uses the `Modelfile` system prompt + MCP retrieval (merging/converting the LoRA adapter into GGUF for Ollama or serving directly via Transformers/vLLM/llama.cpp is a key future upgrade).

---

## 6. Desktop UX & KiCad 10 Integration

- **Single-Window Morphing Floating Bubble (`src/kicad_mcp/ui_panel.py`):**
  - Avoids Windows Tkinter's withdrawn-parent `Toplevel` bug by morphing one `tk.Tk()` window between a draggable `72x72` borderless always-on-top **`KiCad AI`** bubble and a `540x680` full chat & quick-action panel (`KiCad Status`, `Run ERC`, `Run DRC`, `Auto-Fix`, `Clear`, `Hide Bubble`, `Quit`, live `.kicad_mcp_activity.jsonl` streaming).
- **KiCad-Only Lifecycle (Zero Windows Login Overhead):**
  - `--watch-kicad --exit-on-kicad-close` monitors `kicad.exe` / `eeschema.exe` / `pcbnew.exe`, auto-shows the bubble when KiCad opens, and exits cleanly when KiCad closes.
  - `kicad_plugin/launch_kicad_with_ai.pyw` + Start Menu shortcut (`KiCad 10 + AI Assistant`) starts KiCad 10 and the bubble together; `kicad_plugin/kicad_mcp_assistant_plugin.py` also registers a KiCad 10 PCB Editor `ActionPlugin` with single-instance PID locking.
- **Transient Windows File-Lock Resilience:** `_save_schematic` and `_atomic_text_write` include exponential retry backoff for Windows Defender / indexer `PermissionError` during rapid batch edits.

---

## 7. End-to-End Reference Validation (`projects/ble_speaker_20w`)

Built reproducibly via `projects/build_ble_speaker_20w.py` using only MCP server APIs:
- **Hardware:** 80 physical components on an A3 schematic + `135 × 85 mm` 2-layer PCB: 4S Li-ion input (`J7`) + physical slide power switch (`SW5`) + `16.8V` barrel jack (`J1`) + `SS34` ORing (`D3`/`D4`) + `1812` `3A` fuse (`F1`) + `VBAT_SENSE` ADC divider; `USB-C` (`J8`) + `5.1k` CC1/CC2 + `USBLC6-2SC6` ESD (`D6`) + `CH340C` UART (`U6`) + `BOOT_FLASH` (`SW6`); `LM2596S-5` (`+5V`) + `AMS1117-3.3` (`+3.3V`); `ESP32-WROOM-32` (`U2`); `PCM5102A` 32-bit I2S DAC (`U7`); dual `TDA2050` 20W+20W stereo amps (`U3`/`U4`) with `2.2R`/`100nF` Zobel networks; 4× `WS2812B` RGB LEDs + 4 tactile buttons + `3.5 mm` AUX jack + 4× `M3` mounting holes.
- **Verified Checks:** `KiCad ERC: 0 violations`, `check_schematic_rules: passed=True (0 violations)`, `KiCad DRC: 0 violations` (`unconnected=190` pending manual copper routing, `parity=10` benign KiCad 10 `{slash}` warnings).

---

## 8. Current Limitations & Gaps (What Is NOT Built Yet)

1. **No Automated Copper Routing / Zones / Vias / Differential Pairs / Length Tuning:** Boards are placed and net-assigned, but copper traces, power/ground zones (`B` refill), via stitching/fencing, `50 Ω` RF microstrip/CPWG, and `90 Ω` USB diff-pair routing are still manual in KiCad.
2. **No Live In-Memory KiCad 10 IPC API Sync:** Edits are written to disk via `kicad-sch-api` and a `pcbnew` subprocess, requiring manual reload in KiCad. KiCad 9/10 introduced an official **IPC API (`kicad-python` / protobuf over local socket)** that enables real-time in-memory board/selection/highlight updates without file locks.
3. **No Custom Symbol or Footprint Generator (KLC-Compliant):** Currently relies strictly on installed KiCad libraries; cannot yet parametrically generate IPC-7351B footprints (e.g., via `KicadModTree`) or multi-unit `.kicad_sym` symbols from extracted datasheet pin tables.
4. **No Hierarchical Multi-Sheet Schematic Authoring or Bus Routing:** Currently single-sheet (`A4`/`A3`/etc.); large designs (>80 components) need hierarchical sub-sheets (`Power`, `MCU`, `RF`, `Audio`).
5. **No Circuit Simulation (`ngspice` / KiCad SPICE) Integration:** No automated DC operating point, AC Bode plot, transient, or thermal/power-budget verification yet.
6. **4 GB VRAM Local Model Ceiling (`0.5B`):** `qwen2.5:0.5b-instruct` fits easily in 4 GB VRAM alongside KiCad, but struggles with complex multi-step tool calling, long-horizon spatial layout, and reasoning compared to `3B`–`7B` quantized models (e.g., `Q4_K_M` / `Qwen2.5-Coder-3B` / `Qwen3-4B`) or LoRA-merged GGUF exports.
7. **No Opt-In BOM Stock/Lifecycle/MPN Verification or Parametric Placement Optimizer:** No automated component placement optimization (thermal/EMI/ratsnest wirelength minimization) or opt-in DigiKey/Mouser/LCSC/Octopart MPN & EOL check.
8. **No Contrastive RL/Compiler-Feedback Training Dataset:** Current LoRA training uses causal LM next-token prediction over ~82 text chunks rather than structured `(broken_design, erc_drc_error, fixed_tool_calls)` contrastive/DPO/GRPO pairs.

---

## 9. Research Prompts for Gemini Deep Research

Please analyze this architecture and produce a prioritized, deeply technical roadmap answering these questions:

1. **KiCad 10 Official IPC API (`kicad-python`) Migration:** How should we migrate from disk-based `pcbnew` subprocess calls and `.kicad_sch` reloads to KiCad 10's official IPC API for live in-memory PCB updates, live selection context, and zero Windows file-locking conflicts? What operations does KiCad 10's IPC API support vs. still require `kicad-cli` / S-expression editing?
2. **Automated PCB Placement, Routing & Copper Pour Engine:** What is the best open-source stack to integrate cleanly as MCP tools for (a) functional/ratsnest/EMI-aware component placement, (b) automated copper routing (e.g., FreeRouting CLI, TopoR, OrthoRoute, or custom A*/push-and-shove via KiCad IPC), (c) automated `GND`/`Power` copper zones, via stitching, RF via fencing, and `50 Ω`/`90 Ω` controlled-impedance net classes?
3. **Parametric Datasheet-to-Symbol & IPC-7351B Footprint Pipeline:** How can we build a deterministic, zero-hallucination pipeline that extracts pin tables and package drawings from local PDF datasheets (including tables/diagrams via local OCR/VLM) into validated JSON, then generates KLC-passing `.kicad_sym` and `KicadModTree` IPC-7351B `.kicad_mod` files (with 50-70% windowpane thermal paste, NSMD mask, and `.STEP` 3D alignment)?
4. **Best Local Offline Models & LoRA-to-Ollama Workflow for 4 GB VRAM (GTX 1650 + 24 GB RAM):** Which current open-weights models (`1.5B`–`4B` Q4_K_M or MoE) deliver the strongest structured MCP tool-calling accuracy on a 4 GB GPU + 24 GB RAM hybrid setup? What is the cleanest reproducible pipeline to merge our PEFT QLoRA adapter (`models/kicad-adapter`) into GGUF and load it directly in Ollama (`kicad-offline`), and how should we structure a contrastive ERC/DRC compiler-feedback dataset (broken vs. fixed tool-call trajectories) for SFT/DPO?
5. **Closed-Loop Verification & Simulation:** How can we integrate `ngspice` (bundled with KiCad 10), automated power/thermal/IPC-2221 trace-width verification, hierarchical schematic support, and visual schematic/PCB render inspection (`kicad-cli sch/pcb export svg/png` + lightweight VLM layout critic) to catch overlapping text/wires and DFM defects that ERC/DRC miss?
6. **Hardware Architecture & Security Best Practices for an Extensible AI EDA Platform:** How should we design an opt-in plugin/connector layer for MPN lifecycle/stock verification (JLCPCB/LCSC, DigiKey, Mouser), DFM rule-pack imports (JLCPCB, PCBWay, Eurocircuits), and multi-agent specialization (Architect Agent → Schematic Agent → Layout/RF Agent → DFM/ERC/DRC Verifier Agent) while keeping offline-first privacy strict by default?
