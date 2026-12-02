# KiCad MCP Project Handoff

This file is a portable project/session handoff for continuing work in
Antigravity or another coding assistant. It summarizes user requirements,
repository changes, machine/model state, verification, blockers, and next steps.
It does not include private assistant instructions.

## User's goal

Build an advanced, KiCad-focused assistant that works offline by default and
helps design and check complete schematics and PCBs. The requested experience
includes:

- A floating chat panel integrated into the KiCad window, with visible/live
  design updates.
- Local AI inference, no paid online AI calls by default, selectable providers
  only if explicitly configured, and the ability to share work.
- KiCad-specific knowledge for symbols, footprints, datasheets, schematic/PCB
  operations, electrical checks, design rules, and corrections.
- Creation/editing of schematics, boards, footprints, and iterative ERC/DRC
  correction.
- Single-sided (one copper side) and multilayer PCB design.
- Use component datasheets, enclosure/mechanical constraints, manufacturer
  fabrication limits, and applicable standards as evidence.
- Online research, if implemented, must be separate and opt-in.

The user supplied KiCad 10 install path:

`C:\Program Files\KiCad\10.0`

They showed KiCad schematic/PCB menus including symbol placement, wires, labels,
no-connect flags, ERC, footprint placement, vias, zones, dimensions, DRC, rule
editor, cleanup, simulation, and other features. Those screenshots indicate
desired scope, not functionality already implemented in this MCP server.

## Repository

Workspace: `E:\Program\Kicad-MCP-Tool-main`

This repository provides a Python MCP server plus a local Ollama chat bridge,
a floating Tkinter assistant panel, and a KiCad 10 PCB Editor ActionPlugin
launcher. Important files:

- `src\kicad_mcp\server.py` — MCP tools and KiCad CLI/pcbnew integration.
- `src\kicad_mcp\core.py` — safe project paths, PCB outline generation, and
  compliance-review checklist.
- `src\kicad_mcp\pcbnew_bridge.py` — KiCad Python API operation for footprint
  placement.
- `src\kicad_mcp\training.py` — optional offline CUDA LoRA training workflow.
- `src\kicad_mcp\ollama_chat.py` — loopback-only local Ollama chat bridge with
  MCP tool schemas and mutating-tool confirmation (`kicad-mcp-chat`).
- `src\kicad_mcp\ui_panel.py` — floating always-on-top Tkinter assistant panel
  (`kicad-mcp-ui`).
- `kicad_plugin\kicad_mcp_assistant_plugin.py` — KiCad 10 `pcbnew.ActionPlugin`
  launcher for the floating panel.
- `tests\test_core.py`, `tests\test_server.py`, `tests\test_training.py`,
  `tests\test_ollama_chat.py`, `tests\test_ui_panel.py`.
- `examples\rc_filter_demo` — small KiCad ERC/DRC tooling example.
- `README.md` — setup, usage, and limitations.
- `.gitignore` — excludes Python caches, `.venv/`, `.hf_cache/`, generated
  model directory `models/`, etc.

## Implemented code changes

The MCP server currently has these relevant capabilities:

- KiCad 10 detection under the standard Windows installation path and optional
  `KICAD_INSTALL_DIR`; optional explicit `KICAD_CLI` override.
- Automatic discovery of KiCad CLI, bundled Python, symbol libraries, and
  footprint libraries.
- Create project, schematic, starter PCB outline; add symbols; connect pins;
  labels and no-connect; export BOM.
- Select copper count in `create_project`: `copper_layers=1` for single-sided
  routing (KiCad file still has its minimum front/back copper stack), or even
  2 through 32 for multilayer stack declarations.
- Search installed KiCad symbol and footprint libraries.
- Place a PCB footprint only if it matches the schematic footprint; assign
  schematic netlist nets to pads.
- Run KiCad CLI ERC/DRC, perform schematic parity checks, and export Gerber and
  drill files only after DRC passes.
- Search local KiCad documentation without online requests.
- Search project-provided text/PDF datasheets and requirements locally using
  `search_project_documents`; PDF results include page numbers. Scanned PDFs
  need OCR and are not currently supported.
- `set_board_constraints` applies explicit user/manufacturer-provided DRC
  minima to KiCad project rules and default net class. It does not infer a
  fabricator's capability.
- Compliance-review handoff asks for product category, markets, and standards.
  ERC/DRC results are not certification.
- Training corpus contains KiCad workflow and MCP tool descriptions; project
  datasheets are deliberately not included in training.
- `kicad-mcp-chat` (`src\kicad_mcp\ollama_chat.py`) provides a local
  loopback-only Ollama chat bridge (`http://127.0.0.1:11434` by default,
  `DEFAULT_MODEL = "kicad-offline"`, `num_ctx: 8192`) that exposes all 19 MCP
  tools, guards zero-parameter calls against spurious model kwargs, and confirms
  file-modifying tool calls (including `attach_power_symbol`).
- `models\Modelfile.kicad-offline` embeds the strict KiCad 10 design standards
  for both MCP and offline workflows: pre-design subsystem checklist gate,
  standard schematic wire width (`stroke_width=0` / `(width 0) (type default)`),
  90-degree orthogonal Manhattan wires, zero text/symbol/wire overlaps (A3 or
  extra sheets when needed), outward wire stubs (`rotation=180` left-extending
  labels on left pins, horizontal passive Reference/Value text outside bodies),
  real KiCad `power:*` global symbols (`GND`, `+3V3`, `+5V`, `+BATT`, `VBUS`,
  `PWR_FLAG`) instead of plain text power/ground labels, appropriate SMD/THT
  package sizing, and proactive failure-mode + probability analysis.
- `kicad-mcp-ui` (`src\kicad_mcp\ui_panel.py`) provides a floating always-on-top
  Tkinter assistant window with model selection, live `.kicad_mcp_activity.jsonl`
  streaming, edit confirmation dialogs, and `KiCad Status` / `Run ERC` /
  `Run DRC` quick actions.
- `kicad_plugin\kicad_mcp_assistant_plugin.py` provides a KiCad 10 PCB Editor
  `ActionPlugin` (installed via `kicad_mcp_assistant_loader.py` in
  `%USERPROFILE%\Documents\KiCad\10.0\scripting\plugins\`) that derives
  workspace/project context from the open board and launches `kicad-mcp-ui`.
- `src\kicad_mcp\training.py` supports repeatable `--reference-project` flags
  (`extract_reference_project_docs`) to train compact schematic, PCB, project
  rule, BOM, and ERC/DRC summaries into the offline CUDA LoRA adapter.

## Not implemented yet

Do not claim these features work:

- Live in-memory synchronization with an already-open KiCad schematic/PCB
  editor (files are edited on disk; save/reload in KiCad after changes).
- Online research, provider management, shared workspace service, or
  collaboration/sharing UX.
- Autorouting, copper-zone creation/filling, vias/routing tools, stackup editor,
  actual footprint library authoring/editor workflows, schematic simulator,
  hierarchical sheets, GUI cleanup/repair operations, and every KiCad menu
  operation shown in user screenshots.
- Automatic datasheet retrieval or standards/legal research. Datasheet text
  must be supplied in the project folder. Regulatory requirements must be
  researched for the declared product category and target jurisdiction.
- Full formal verification/certification. ERC/DRC check configured rules only.

PCB width/height come from enclosure, connector, and mechanical needs; there
is no one universal statutory PCB dimension. DRC minima should come from the
selected board manufacturer's published capabilities and actual requirements.
Never silently invent standards, datasheet limits, or manufacturer capabilities.

## User machine and model

- Windows.
- Reported hardware: 24 GB RAM and NVIDIA GPU with 4 GB VRAM.
- Actual GPU observed by `nvidia-smi`: NVIDIA GeForce GTX 1650, 4096 MiB.
- Python 3.14.6 is installed at
  `C:\Users\Shri1\AppData\Local\Programs\Python\Python314\python.exe`.
- `.venv` was recreated from Python 3.14.6 (removing the stale reference to
  `C:\Espressif\tools\python\python.exe`).
- Python 3.14.6 is verified compatible with both the core `kicad-mcp` server
  and the CUDA training stack (`torch 2.11.0+cu128`, `transformers 4.57.6`,
  `peft 0.22.0`, `bitsandbytes 0.50.2`, `datasets 4.8.5`, `accelerate 1.16.0`).
  `torch.cuda.is_available()` returns `True` (`NVIDIA GeForce GTX 1650`).
- Local Ollama model `qwen2.5:0.5b-instruct` (379 MB) is installed and tested
  over `http://127.0.0.1:11434`.

## Training/model download state

- Base model `Qwen/Qwen2.5-0.5B-Instruct` was downloaded into
  `models\Qwen2.5-0.5B-Instruct` using `HF_HOME=E:\Program\Kicad-MCP-Tool-main\.hf_cache`
  (`.hf_cache/` is excluded in `.gitignore`). Verified files include
  `config.json`, `LICENSE`, tokenizer files, and `model.safetensors`
  (988,097,824 bytes).
- `training.py` expects a local Transformers directory with `config.json`,
  tokenizer files, and supported weight files, forces Transformers offline mode,
  and configures `use_reentrant=False` + `enable_input_require_grads()` for
  4-bit QLoRA gradient checkpointing.
- `README.md` was synced to remove the obsolete `--allow-download` flag.
- A 25-step CUDA QLoRA fine-tune completed on `NVIDIA GeForce GTX 1650`
  (`215.16s`, `train_loss: 3.5680`), saving `models\kicad-adapter\adapter_config.json`,
  `adapter_model.safetensors` (1,093,728 bytes), and `training_manifest.json`
  (`mcp_tool_count: 19`, `reference_document_count: 13`, `training_text_count: 59`)
  covering `_KICAD_WORKFLOW`, all 19 MCP tools, and both user-supplied reference
  projects (`STM32L0-ESP32-Breakout-Board-master` and
  `ESP32-WROOM-Development-Board-main`).
- Local Ollama model `kicad-offline` was created from `models\Modelfile.kicad-offline`
  on top of `qwen2.5:0.5b-instruct` with `num_ctx 8192` and all enforced rules.
- Note: installed KiCad manuals were not found under `share\doc\kicad`
  (`installed_kicad_document_count: 0`), and reference project PDF datasheets
  stay in local retrieval (`search_project_documents`) rather than LoRA weights.
  Set `KICAD_DOC_ROOT` if local KiCad manuals are installed elsewhere.

## Other environment issue: Qwen Code npm installer

User attempted `ollama launch qwen`, which tries to install Qwen Code (a coding
agent CLI), not download/train the Qwen language model.

- PowerShell resolves `npm` to a script that fails authorization.
- Direct `D:\Program Files\nodejs\npm.cmd` correctly ran npm 11.19.0.
- Global install then failed with `EPERM` while creating
  `C:\Users\Shri1\AppData\Roaming\npm\node_modules\@qwen-code`.
- This is separate from local Ollama inference and separate from the KiCad
  Python server. Do not retry global writes unless the sandbox authorizes them.

## Verification performed

- Full test suite on Python 3.14.6: `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`
  passed all 31 tests in 2.965s (`test_core.py`, `test_server.py`,
  `test_training.py`, `test_ollama_chat.py`, `test_ui_panel.py`).
- Reference project `projects\ble_speaker_20w` (`projects\build_ble_speaker_20w.py`,
  A3 schematic + 135x85 mm 2-layer PCB, 80 physical footprints) verified with
  `ERC: success=True violations=0`, `DRC: violations=0` (`unconnected=189`), and
  all 268 schematic wires using `(width 0) (type default)`.
- Live local Ollama smoke test: `.\.venv\Scripts\kicad-mcp-chat.exe --list-models`
  and `--model qwen2.5:0.5b-instruct --prompt "Call get_kicad_status and summarize the result."`
  executed `[tool:get_kicad_status] OK` and returned a summary.
- `.\.venv\Scripts\kicad-mcp-ui.exe --help` verified CLI entrypoint, and
  `kicad_mcp_assistant_loader.py` was verified under KiCad 10's bundled Python.
- 25-step CUDA LoRA fine-tune (`kicad-mcp-train.exe` with both reference KiCad
  projects) completed on `NVIDIA GeForce GTX 1650` (`models\kicad-adapter\training_manifest.json`).

## Recommended next steps

1. Copy `kicad_plugin\kicad_mcp_assistant_plugin.py` into
   `%USERPROFILE%\Documents\KiCad\10.0\scripting\plugins\` and test launching it
   from KiCad 10 PCB Editor (`Tools -> External Plugins`).
2. Add missing schematic/PCB workflows incrementally (routing, zones, footprint
   assignment/library support, simulations, hierarchical sheets), each backed
   by KiCad 10 CLI/API validation and focused tests.
3. Keep datasheet references, units/revisions, board shop rules, mechanical
   constraints, and regulatory jurisdiction explicit in every design workflow.

## Useful commands

Check KiCad CLI:

```powershell
& "C:\Program Files\KiCad\10.0\bin\kicad-cli.exe" version
```

Check local Ollama model (outside a sandbox that blocks localhost):

```powershell
ollama list
ollama run qwen2.5:0.5b-instruct
```

Current trainer's expected local model invocation:

```powershell
kicad-mcp-train `
  --model ".\models\Qwen2.5-0.5B-Instruct" `
  --output ".\models\kicad-adapter" `
  --sequence-length 128 `
  --max-steps 5
```

Launch local Ollama chat or the floating assistant panel:

```powershell
kicad-mcp-chat --model qwen2.5:0.5b-instruct
kicad-mcp-ui --model qwen2.5:0.5b-instruct
```


---

## Phases 1–7 Advanced Upgrade Summary (48 MCP Tools)
- **Phase 1 (Model & Router):** Upgraded `kicad-offline` to `qwen3.5:2b` (2.7 GB) with 4 GB VRAM Ollama tuning (`scripts/tune_ollama_4gb.ps1`) and deterministic tool-filtered 4-phase routing (`src/kicad_mcp/agent_router.py`).
- **Multi-API Settings Panel:** Added 4-tab Settings dialog (`src/kicad_mcp/settings.py`, `src/kicad_mcp/settings_dialog.py`) stored outside git in `%APPDATA%\kicad-mcp\settings.json`, supporting Ollama, OpenAI, Gemini, Anthropic, OpenRouter, Groq, LM Studio, unlimited Custom APIs, and BOM keys with strict offline-by-default guardrails.
- **Phase 2 (`kipy` IPC Bridge):** Added singleton KiCad 10 IPC client (`src/kicad_mcp/ipc_bridge.py`) with `AS_BUSY` backoff, single-step Undo commits (`begin_commit`/`push_commit`/`drop_commit`), dual-mode fallback, and automatic live selection context injection in `ui_panel.py`.
- **Phase 3 (Layout Engine):** Added `src/kicad_mcp/layout_engine.py` (`calculate_controlled_impedance`, `optimize_placement`, `add_copper_zone_and_stitching`, `run_local_autorouter`) + `scripts/install_freerouting.ps1` (`tools/freerouting-2.6.0.jar`).
- **Phase 4 (Library Engine):** Added `src/kicad_mcp/library_engine.py` (`extract_datasheet_part_spec`, `generate_custom_symbol`, `generate_ipc7351_footprint`) with Pydantic pinout invariants, `BOTTOM_VIEW` anti-mirroring, 55–65% windowpane EP paste, and KLC checks.
- **Phase 5 (Verification & VLM Critic):** Added `src/kicad_mcp/verification_engine.py` (`export_spice_netlist`, `run_spice_sim` via KiCad 10's bundled `ngspice.dll`, `audit_power_and_thermal` IPC-2221, `create_hierarchical_sheet`, `inspect_visual_layout` SVG + `pypdfium2` PNG + local `qwen3.5:2b` VLM critique).
- **Phase 6–7 (Fab DFM, BOM & DPO):** Added `profiles/*.json` + `src/kicad_mcp/fab_profiles.py` (`.kicad_pro` + `.kicad_dru`), `src/kicad_mcp/bom_offline.py` (offline SQLite LCSC/JLCPCB), `src/kicad_mcp/bom_online.py` (strictly opt-in Mouser/DigiKey/Octopart), `src/kicad_mcp/dpo_pipeline.py`, and `scripts/export_lora_to_gguf.ps1`.
