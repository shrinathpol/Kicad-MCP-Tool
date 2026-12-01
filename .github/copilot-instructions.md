# GitHub Copilot Instructions — KiCad MCP Tool

This repository provides a local, offline-first KiCad 10 MCP server (`kicad-mcp`), an Ollama chat bridge (`kicad-mcp-chat`), a floating Tkinter assistant (`kicad-mcp-ui`), a KiCad 10 PCB Editor `ActionPlugin`, and an optional offline CUDA QLoRA trainer (`kicad-mcp-train`).

## 1. Environment & Key Commands (Windows / KiCad 10)
- **KiCad 10 install:** `C:\Program Files\KiCad\10.0` (`kicad-cli.exe`, bundled Python for `pcbnew`).
- **Virtual environment:** `.venv` (Python 3.14.6, CUDA-enabled PyTorch + `kicad-sch-api` + `mcp`).
- **Run full unit test suite (33 tests):**
  ```powershell
  .\.venv\Scripts\python.exe -m unittest discover -s tests -v
  ```
- **Run local offline chat / floating UI (default model `kicad-offline`, `num_ctx: 8192`):**
  ```powershell
  .\.venv\Scripts\kicad-mcp-chat.exe --model kicad-offline
  .\.venv\Scripts\kicad-mcp-ui.exe --model kicad-offline --workspace .\projects
  ```
- **Rebuild local Ollama model:** `ollama create kicad-offline -f .\models\Modelfile.kicad-offline`
- **Train offline CUDA LoRA adapter (supports repeatable `--reference-project`):**
  ```powershell
  .\.venv\Scripts\kicad-mcp-train.exe --model ".\models\Qwen2.5-0.5B-Instruct" --output ".\models\kicad-adapter" --sequence-length 128 --max-steps 25
  ```

## 2. Architecture & Reference Documents
- `src/kicad_mcp/server.py` — 21 MCP tools including `create_project`, `add_component` (100-mil grid snap + passive text placement), `connect_component_pins` (90° orthogonal default-width deduplicated wires), `attach_power_symbol` (BFS stacked-pin deduplication), `label_component_pin` (outward wire stubs + 180° left-facing labels), `check_schematic_rules`, `auto_fix_schematic`, `run_erc`, `run_drc`, `place_footprint`, `set_board_constraints`, `export_bom`, `export_manufacturing_files`.
- `src/kicad_mcp/ollama_chat.py` — Loopback-only Ollama bridge with `MUTATING_TOOLS` confirmation.
- `src/kicad_mcp/ui_panel.py` & `kicad_plugin/kicad_mcp_assistant_plugin.py` — Floating UI panel + KiCad 10 `ActionPlugin`.
- `src/kicad_mcp/training.py` — Offline CUDA QLoRA trainer (automatically ingests `KICAD_DESIGN_RULES.md`, `PCB_DESIGN_GUIDE.md`, `EDA_AI_FAILURE_MODES_AND_LIBRARY_GUIDE.md`, all MCP tools, and optional `--reference-project` boards).
- Full engineering references in repo root:
  - `KICAD_DESIGN_RULES.md` — Canonical KiCad schematic/PCB rules.
  - `PCB_DESIGN_GUIDE.md` — 4-layer stackups, 50-Ohm RF/CPWG/antenna keepouts, Li-ion safety, IPC/FCC/CE/WPC-BIS standards, KiCad Net Classes, ERC/DRC fixes, and pre-fab checklist.
  - `EDA_AI_FAILURE_MODES_AND_LIBRARY_GUIDE.md` — AI EDA failure modes, deterministic guardrails, IEEE/IEC symbol rules, and IPC-7351B footprint engineering.
  - `ANTIGRAVITY_HANDOFF.md` — Detailed implementation & verification handoff.

## 3. Mandatory KiCad Design Rules
1. **Offline-first:** Keep schematic/PCB generation, ERC/DRC, and inference offline on localhost by default; external datasheet or BOM stock lookups must remain separate and opt-in.
2. **Pre-design checklist:** Before creating a project or placing parts, confirm (1) power source, BMS/charger, and a **physical power button/switch**, (2) MCU/radio & USB-C/SWD coding interface + `BOOT`/`RESET`, (3) functional stage (channels, wattage, I2S DAC, loads), (4) user controls & I/O, (5) protection & stability (fuses, ORing diodes, USB ESD, amp Zobel networks), and (6) enclosure size, `M3` mounting holes, copper layers, fabricator DRC limits, and target-market standards.
3. **100-mil grid, 90° wires & standard width:** Place symbols on the `100 mil` (`2.54 mm`) grid; use strictly 90° orthogonal Manhattan wires with KiCad's standard wire width (`stroke_width=0` -> `(width 0) (type default)`, `6 mil` / `0.1524 mm`); never draw diagonal/45° wires or duplicate overlapping segments; avoid 4-way wire junctions.
4. **Zero overlaps & clean text:** Keep all symbols, wires, Reference/Value text, net labels, and power symbols non-overlapping and inside sheet bounds (use `A3` or extra sheets when needed). Keep passive text horizontal outside bodies and left-facing labels rotated `180°` on outward stubs.
5. **Real global `power:*` symbols & stacked-pin deduplication:** Never use plain text labels for power/ground rails. Always audit merged/stacked pins (e.g., `ESP32-WROOM-32` GND `1/15/38/39`, `USB-C` `A1/B1/A12/B12` and `A4/B4/A9/B9`) and attach **one single shared power/GND symbol** per stacked or tied group.
6. **Engineering SMD/THT sizing:** `0603` (signals/3.3V-5V decoupling), `0805` (audio coupling, >=25V/50V snubbers, LEDs), `1206` (10uF-22uF bulk MLCCs, 2.2R Zobel resistors), `SMB`/`SMA` (3A/1A Schottky diodes), `1812` (3A fuses), radial THT (`D8`/`D10`/`D12.5mm` electrolytics).
7. **Closed-loop verification & risk review:** Never hallucinate pinouts or footprints—verify against installed KiCad libraries (`search_symbols`, `search_footprints`) or supplied datasheets (`search_project_documents`). Run `check_schematic_rules`, `auto_fix_schematic`, `run_erc`, and `run_drc` after edits; proactively report thermal, battery/BMS, EMI/RF, and copper-routing risks with likelihood/severity (High/Medium/Low). Never claim ERC/DRC certifies regulatory compliance or that an unrouted board is fab-ready.
