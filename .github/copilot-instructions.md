# GitHub Copilot Instructions — KiCad MCP Tool

This repository provides a local, offline-first KiCad 10 MCP server (`kicad-mcp`), an Ollama chat bridge (`kicad-mcp-chat`), a floating Tkinter assistant (`kicad-mcp-ui`), a KiCad 10 PCB Editor `ActionPlugin`, and an optional offline CUDA QLoRA trainer (`kicad-mcp-train`).
The trainer uses NVIDIA CUDA only; verify the NVIDIA device with `nvidia-smi` and `torch.cuda.get_device_name()` before training. Do not select or fall back to Intel integrated graphics.

## 1. Environment & Key Commands (Windows / KiCad 10)
- **KiCad 10 install:** `C:\Program Files\KiCad\10.0` (`kicad-cli.exe`, bundled Python for `pcbnew`).
- **Virtual environment:** `.venv` (Python 3.14.6, CUDA-enabled PyTorch + `kicad-sch-api` + `mcp`).
- **Run the full unit test suite:**
  ```powershell
  .\.venv\Scripts\python.exe -m unittest discover -s tests -v
  ```
- **Run local offline chat / floating UI (default model `kicad-offline`, `num_ctx: 8192`):**
  ```powershell
  .\.venv\Scripts\kicad-mcp-chat.exe --model kicad-offline
  .\.venv\Scripts\kicad-mcp-ui.exe --model kicad-offline --workspace .\projects
  ```
- **Rebuild local Ollama model:** `ollama create kicad-offline -f .\models\Modelfile.kicad-offline`
- **Automatically discover, then train on NVIDIA CUDA (Ctrl+C or 80% held-out next-token accuracy stops the run):**
  ```powershell
  .\.venv\Scripts\python.exe -m kicad_mcp.training --auto-discover-github --github-reference-query "LoRa KiCad PCB license:MIT" --until-stopped --target-validation-accuracy 0.8 --eval-steps 25 --model ".\models\Qwen2.5-0.5B-Instruct" --output ".\models\kicad-adapter-exp-01" --docs-root ".\training-data\manuals\KiCad-10.0" --sequence-length 128 --batch-size 2 --gradient-accumulation-steps 4 --reference-project ".\projects\STM32L0-ESP32-Breakout-Board-master" --reference-project ".\projects\ESP32-WROOM-Development-Board-main" --reference-schematic ".\projects\ble_speaker_20w\ble_speaker_20w.kicad_sch"
  ```
- **Optional reference download without starting training:**
  ```powershell
  .\.venv\Scripts\python.exe -m kicad_mcp.fetch_references --query "ESP32 KiCad PCB project license:MIT" --query "ESP32 mini PCB license:MIT" --max-repositories 2
  ```

## 2. Architecture & Reference Documents
- `src/kicad_mcp/server.py` — **48 MCP tools** across 7 phases:
  - *Core & Calculators:* `get_kicad_status`, `calculate_ohms_law`, `calculate_voltage_divider`, `calculate_led_series_resistor`, `calculate_rc_lowpass`, `search_symbols`, `search_footprints`, `search_kicad_docs`, `search_project_documents`, `create_project`, `add_component`, `connect_component_pins`, `attach_power_symbol`, `mark_pin_no_connect`, `label_component_pin`, `add_net_label`, `check_schematic_rules`, `auto_fix_schematic`, `run_erc`, `set_board_constraints`, `auto_size_board_outline`, `place_footprint`, `run_drc`, `export_bom`, `export_manufacturing_files`, `review_compliance`.
  - *Phase 2 (KiCad 10 IPC API `kipy`):* `get_kicad_ipc_status`, `get_live_selection`, `get_live_board_summary`, `refill_live_zones`, `move_footprint_live`.
  - *Phase 3 (Layout, Impedance & Routing):* `calculate_controlled_impedance`, `optimize_placement`, `add_copper_zone_and_stitching`, `run_local_autorouter`.
  - *Phase 4 (Datasheet & IPC-7351B Library Pipeline):* `extract_datasheet_part_spec`, `generate_custom_symbol`, `generate_ipc7351_footprint`.
  - *Phase 5 (Verification & Visual Critic):* `export_spice_netlist`, `run_spice_sim` (KiCad 10 bundled `ngspice.dll`), `audit_power_and_thermal` (IPC-2221), `create_hierarchical_sheet`, `inspect_visual_layout` (SVG + `pypdfium2` PNG + local `qwen3.5:2b` VLM).
  - *Phase 6–7 (Fab DFM, Offline/Opt-In BOM & DPO):* `list_fab_profiles`, `apply_fab_profile` (`.kicad_pro` + `.kicad_dru`), `lookup_offline_part` (SQLite), `lookup_live_bom_stock` (opt-in Mouser/DigiKey/Octopart), `generate_contrastive_dpo_dataset`.
- `src/kicad_mcp/agent_router.py` & `src/kicad_mcp/ollama_chat.py` — Tool-filtered 4-phase router (`architect`, `schematic`, `layout`, `verify`, `auto`, `all`) running on **`qwen3.5:2b`** (`kicad-offline`, 4 GB VRAM tuned) plus opt-in OpenAI-compatible & Anthropic API backends.
- `src/kicad_mcp/settings.py` & `src/kicad_mcp/settings_dialog.py` — Tabbed Settings panel (`AI & APIs`, `Custom APIs`, `BOM / Parts APIs`, `KiCad & VRAM`) persisted outside git in `%APPDATA%\kicad-mcp\settings.json`.
- `src/kicad_mcp/ui_panel.py` & `kicad_plugin/kicad_mcp_assistant_plugin.py` — Floating mobile-style `KiCad AI` bubble with live KiCad 10 selection injection and `ActionPlugin`.
- `src/kicad_mcp/training.py` — CUDA QLoRA trainer with opt-in bounded GitHub project discovery, held-out evaluation, 80% next-token target, and graceful Ctrl+C save. Automatically ingests verified records from `training-data/feedback`.
- `docs/MODEL_TRAINING.md` — NVIDIA setup, one-command training, reference discovery, failure-feedback format, and accuracy/stopping limitations.
- Full engineering references in `docs/`:
  - `docs/KICAD_DESIGN_RULES.md` — Canonical KiCad schematic/PCB rules.
  - `docs/PCB_DESIGN_GUIDE.md` — 4-layer stackups, 50-Ohm RF/CPWG/antenna keepouts, Li-ion safety, IPC/FCC/CE/WPC-BIS standards, KiCad Net Classes, ERC/DRC fixes, and pre-fab checklist.
  - `docs/EDA_AI_FAILURE_MODES_AND_LIBRARY_GUIDE.md` — AI EDA failure modes, deterministic guardrails, IEEE/IEC symbol rules, and IPC-7351B footprint engineering.
  - `docs/ANTIGRAVITY_HANDOFF.md` — Detailed implementation & verification handoff.

## 3. Mandatory KiCad Design Rules
1. **Offline-first:** Keep schematic/PCB generation, ERC/DRC, and inference offline on localhost by default; external datasheet or BOM stock lookups must remain separate and opt-in.
2. **Pre-design checklist:** Before creating a project or placing parts, confirm (1) power source, BMS/charger, and a **physical power button/switch**, (2) MCU/radio & USB-C/SWD coding interface + `BOOT`/`RESET`, (3) functional stage (channels, wattage, I2S DAC, loads), (4) user controls & I/O, (5) protection & stability (fuses, ORing diodes, USB ESD, amp Zobel networks), and (6) enclosure size, `M3` mounting holes, copper layers, fabricator DRC limits, and target-market standards.
3. **100-mil grid, 90° wires & standard width:** Place symbols on the `100 mil` (`2.54 mm`) grid; use strictly 90° orthogonal Manhattan wires with KiCad's standard wire width (`stroke_width=0` -> `(width 0) (type default)`, `6 mil` / `0.1524 mm`); never draw diagonal/45° wires or duplicate overlapping segments; avoid 4-way wire junctions.
4. **Zero overlaps & clean text:** Keep all symbols, wires, Reference/Value text, net labels, and power symbols non-overlapping and inside sheet bounds (use `A3` or extra sheets when needed). Keep passive text horizontal outside bodies and left-facing labels rotated `180°` on outward stubs.
5. **Real global `power:*` symbols & stacked-pin deduplication:** Never use plain text labels for power/ground rails. Always audit merged/stacked pins (e.g., `ESP32-WROOM-32` GND `1/15/38/39`, `USB-C` `A1/B1/A12/B12` and `A4/B4/A9/B9`) and attach **one single shared power/GND symbol** per stacked or tied group.
6. **Engineering SMD/THT sizing:** `0603` (signals/3.3V-5V decoupling), `0805` (audio coupling, >=25V/50V snubbers, LEDs), `1206` (10uF-22uF bulk MLCCs, 2.2R Zobel resistors), `SMB`/`SMA` (3A/1A Schottky diodes), `1812` (3A fuses), radial THT (`D8`/`D10`/`D12.5mm` electrolytics).
7. **Closed-loop verification & risk review:** Never hallucinate pinouts or footprints—verify against installed KiCad libraries (`search_symbols`, `search_footprints`) or supplied datasheets (`search_project_documents`). Run `check_schematic_rules`, `auto_fix_schematic`, `run_erc`, and `run_drc` after edits; proactively report thermal, battery/BMS, EMI/RF, and copper-routing risks with likelihood/severity (High/Medium/Low). Never claim ERC/DRC certifies regulatory compliance or that an unrouted board is fab-ready.
