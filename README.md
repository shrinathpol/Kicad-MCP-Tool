# KiCad MCP

A local, offline-first Model Context Protocol (MCP) server (**48 tools**) and floating
**KiCad AI** assistant for KiCad 10: schematic/PCB creation, KiCad 10 live IPC (`kipy`),
controlled-impedance & HPWL placement, IPC-7351B custom footprints, bundled `ngspice`
simulation, IPC-2221 power/thermal audits, fab `.kicad_dru` rule-packs, and multi-provider
API support (offline Ollama by default; optional OpenAI/Gemini/Claude/Custom APIs in Settings).

## Easy 1-Click Windows Setup

1. Install **KiCad 10**, **Python 3.10+**, and (for offline AI) **Ollama**.
2. Double-click **`install.bat`** in this folder (or run `powershell -ExecutionPolicy Bypass -File scripts\setup_wizard.ps1`).
   - Creates `.venv` and installs all dependencies (`kicad-python`, `kicad-sch-api`, `pypdfium2`, `pillow`).
   - Configures Ollama for 4 GB VRAM GPUs, pulls `qwen3.5:2b`, and builds `kicad-offline`.
   - Installs the KiCad 10 PCB Editor plugin and creates the **`KiCad 10 + AI Assistant`** Desktop & Start Menu launcher (starts **only** when KiCad opens and exits when KiCad closes — nothing runs at Windows login).
3. Double-click **`KiCad 10 + AI Assistant`** on your Desktop and click the floating **`KiCad AI`** bubble.
   - Click **`Setup`** inside the panel anytime for a 1-click health check, or **`Settings`** to add OpenAI/Gemini/Claude/Custom APIs and BOM keys.

## Scope and limitations

- Creates native KiCad project, schematic, and starter board files; adds symbols,
  connects schematic pins, assigns footprints, and places schematic-matched
  footprints on the PCB.
- Creates a configurable board outline (default 50 mm x 35 mm) with single-sided
  routing or an even 2-32 copper-layer stack. After placing footprints,
  `auto_size_board_outline` can fit the starter rectangle around their bounds
  with a chosen margin. This is only a preliminary fit; check the enclosure,
  connectors, mounting holes, and manufacturer rules. KiCad represents
  single-sided boards using its two-layer stack; keep routing on one copper side.
- Supports explicitly marking unused schematic pins as no-connect.
- Can place net labels directly on component pins.
- Places schematic-matched board footprints (including 45-degree rotations)
  and assigns their pad nets when KiCad's `pcbnew` Python API and footprint
  libraries are available. Copper routing remains a manual step; the server
  does not autoroute.
- Runs KiCad CLI ERC and DRC, including schematic parity checks, when
  KiCad 10 is installed.
- Exports Gerber and drill files only after KiCad DRC passes.
- Searches local KiCad documentation without sending search queries online.
- Searches project-provided component datasheets and requirements locally,
  including text-based PDFs. Scanned/image-only PDFs require OCR and are reported
  as unsupported.
- Applies explicitly supplied manufacturer minimums to KiCad DRC rules and the
  default net class; it does not guess fabrication capabilities.
- Edits project files on disk and includes an offline floating Tkinter chat panel
  (`kicad-mcp-ui`) plus a KiCad 10 PCB Editor ActionPlugin launcher
  (`kicad_plugin/kicad_mcp_assistant_plugin.py`). It does not yet perform live
  in-memory synchronization with an already-open KiCad editor (save/reload in
  KiCad after disk edits).
- Does not expose every KiCad menu operation: automatic routing, copper-zone
  editing/filling, schematic simulation, hierarchical sheet management, and
  GUI cleanup/repair tools still require KiCad or additional integrations.
- Provides an EMC/regulatory review handoff that asks for target markets and
  standards instead of silently assuming them, plus an explicitly unassessed EMC
  design-review checklist.

ERC/DRC are design checks, not certification. EMC, electrical safety, radio,
environmental, and other compliance depend on product details and applicable
jurisdictions and may require qualified review and accredited laboratory tests.
The server must not claim that a design is compliant based solely on tool output.
There is no universal regulated PCB width or height: these come from enclosure
and mechanical requirements. The create-project size range is only a sanity
guard. DRC checks the board constraints configured in the project; set clearances,
track widths, vias, and edge constraints from the selected board manufacturer's
capabilities and applicable requirements before relying on DRC.

## Install

Use Python 3.10 or later and KiCad 10.x for native ERC/DRC checks:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
```

Install KiCad 10.x separately. On Windows, the server detects the standard
`C:\Program Files\KiCad\10.0` installation automatically. For a custom install
directory, configure it without changing `PATH`:

```powershell
$env:KICAD_INSTALL_DIR = "C:\Program Files\KiCad\10.0"
```

The install directory is also used to locate KiCad's symbols, footprints, and
bundled Python. You can override these paths with `KICAD_CLI`, `KICAD_PYTHON`,
`KICAD_FOOTPRINT_ROOT`, and `KICAD_SYMBOL_DIR` when needed. KiCad versions other
than 10.x are rejected by native ERC/DRC tools.

## Offline AI

This project does not ship model weights. It includes an optional CUDA LoRA
fine-tuning command that creates a KiCad adapter from local KiCad documentation,
the MCP tool descriptions, and the KiCad workflow. It does not train a model
from scratch. `search_kicad_docs` also retrieves local documentation at use time;
set `KICAD_DOC_ROOT` if it is not under the detected KiCad installation.
Retrieval remains important because a small adapter cannot memorize every API
detail. The default training mode does not download model files or make online
AI calls.

With 24 GB RAM and a 4 GB NVIDIA GPU, start with a small causal model (around
0.5B parameters), sequence length 128, micro-batch 2, and gradient accumulation
4. The trainer uses gradient checkpointing and 4-bit quantization to stay within
that memory profile. The example uses Qwen2.5-0.5B-Instruct; review its model
card and license before use.
The exact fit depends on the base model and GPU memory already in use. The
trainer requires CUDA-enabled PyTorch plus the optional dependencies. Install
the CUDA-enabled PyTorch build selected for your NVIDIA driver from the
[PyTorch installation selector](https://pytorch.org/get-started/locally/), then:

```powershell
python -m pip install -e ".[training]"

# Confirm the NVIDIA driver and CUDA-enabled PyTorch see the NVIDIA GPU.
nvidia-smi
.\.venv\Scripts\python.exe -c "import torch; assert torch.cuda.is_available(), 'CUDA unavailable'; print(torch.cuda.get_device_name(torch.cuda.current_device()))"

# Provide an existing local causal model directory containing config.json,
# tokenizer files, and supported model weights (offline mode; no downloads).
kicad-mcp-train `
  --model ".\models\Qwen2.5-0.5B-Instruct" `
  --output ".\models\kicad-adapter" `
  --sequence-length 128 `
  --max-steps 50
```

The output is a LoRA adapter, not a standalone model. Training uses only the
local documentation tree, this server's KiCad MCP tool descriptions, and its
KiCad design workflow by default. To add local reference boards or individual
schematics, repeat `--reference-project` or `--reference-schematic`; project
directories must be readable, while a standalone schematic is summarized
without reading other project files:

```powershell
kicad-mcp-train `
  --model ".\models\Qwen2.5-0.5B-Instruct" `
  --output ".\models\kicad-adapter-v0.2.0" `
  --docs-root ".\training-data\manuals\KiCad-10.0" `
  --sequence-length 128 `
  --batch-size 2 `
  --gradient-accumulation-steps 4 `
  --max-steps 50 `
  --reference-project ".\projects\STM32L0-ESP32-Breakout-Board-master" `
  --reference-project ".\projects\ESP32-WROOM-Development-Board-main" `
  --reference-schematic ".\projects\ble_speaker_20w\ble_speaker_20w.kicad_sch" `
  --reference-project ".\training-data\public-kicad\Teensy-4.1-example" `
  --reference-project ".\training-data\public-kicad\IoT12"
```

Reference schematics are converted to compact summaries of components,
footprints, wires, labels, and page size; project references can also contribute
README, BOM, PCB, board-rule, and ERC/DRC report summaries. Use only designs you
have permission to use for training, and avoid confidential projects. Nine
official KiCad 10.0 HTML manuals and nine license-identified public hardware
repositories are available under `training-data`; their sources, revisions,
and licenses are recorded in [training-data/README.md](./training-data/README.md).
The trainer is not limited to those examples: repeat `--reference-project` for
any local KiCad project you have permission to use (including ESP32 Mini
variants). Supply the exact board/module datasheet separately and verify its
pinout and footprint; reference-project summaries are not a substitute for
part-specific engineering checks.
To find references online without entering repository URLs, first run
`.\.venv\Scripts\python.exe -m kicad_mcp.fetch_references --query "ESP32 mini PCB license:MIT"`;
GitHub search is explicitly opt-in, downloads are license-filtered and pinned,
and discovered projects are automatically included by the later training run.
Alternatively, add `--auto-discover-github` to the training command to search
common ESP32, STM32, Arduino, and RP2040 topics before it starts training. It is
bounded by repository count and size; additional families can be supplied as
search topics. Without that flag, training does not make network requests.
Model weights are never downloaded by the trainer. See
[MODEL_TRAINING.md](./MODEL_TRAINING.md) for the one-command workflow and the
until-Ctrl+C/80%-held-out-token-accuracy stop options. This 80% language metric
does not mean 80% circuit-design accuracy. Standards are domain- and
market-specific: the built-in guides include applicable identifiers
and workflow, but do not contain all copyrighted IEEE/IEC/IPC standards. Use
official freely available material or licensed local copies, and verify the
edition and applicability before relying on any requirement. A 4 GB GPU can
still run out of memory, so close other GPU-heavy applications.

The base model retains its original general pretraining; KiCad-only training
data does not erase that knowledge. Keep the assistant's system prompt scoped to
KiCad and use local documentation retrieval to ground API details.
Each training run writes a manifest with source-document/dataset hashes,
base/adapter fingerprints, repository revision and dirty status, plus training
and held-out sequence counts, validation accuracy, stop reason, settings, and
loss/runtime metrics. Verified mistake/correction records in
`training-data\feedback` are included in future runs.
No fine-tuned model can guarantee 100% electrical or design accuracy, and
training examples may themselves contain mistakes. Treat model output as a
draft: verify part numbers, pinouts, ratings, and footprints against the exact
datasheets and installed KiCad libraries, then run schematic-rule checks and
ERC/DRC and review unresolved findings before fabrication.
See [MODEL_TRAINING.md](./MODEL_TRAINING.md) for NVIDIA GPU verification and a
repeatable training, held-out evaluation, and stabilization workflow.

### Component datasheets and design constraints

Put component datasheets and project requirements under the project directory
(for example, in a `documents` subfolder), then call `search_project_documents`
with the component, parameter, or requirement you need. Supported formats are
PDF, HTML, Markdown, RST, AsciiDoc, and plain text. This search stays local; it
does not upload project files or use online AI. Verify the cited part number,
document revision, units, and operating conditions before applying a datasheet
limit. The trainer deliberately does not train on project datasheets.

For board dimensions, provide the enclosure/connector/mechanical envelope;
there is no universal PCB width/height standard. Select `copper_layers=1` for a
single-sided design, or an even value from 2 through 32 for multilayer. Configure
the KiCad board setup's DRC clearances, widths, via limits, and edge constraints
from the board shop's published rules, then call `set_board_constraints` with
those explicit millimeter values. ERC/DRC report against those settings; they do
not discover every legal requirement or certify a product. Online regulatory
research is not automated; provide the applicable market/standard and reference
documents for review.

Set `KICAD_MCP_WORKSPACE` to the parent directory where MCP-created projects may
be stored. If unset, the server uses its current working directory. Projects are
created beneath this directory; names cannot contain path separators.

## Run

```powershell
$env:KICAD_MCP_WORKSPACE = "D:\KiCadProjects"
kicad-mcp
```

The server uses MCP over standard input/output (`stdio`), supported by MCP-capable
clients. Example generic client configuration:

```json
{
  "mcpServers": {
    "kicad": {
      "command": "D:\\path\\to\\python.exe",
      "args": ["-m", "kicad_mcp.server"],
      "env": {
        "KICAD_MCP_WORKSPACE": "D:\\KiCadProjects",
        "KICAD_INSTALL_DIR": "C:\\Program Files\\KiCad\\10.0"
      }
    }
  }
}
```

Configure this server in any client that supports MCP stdio. The exact settings
file and model support vary by client.

## Local Ollama chat bridge

To chat with a local Ollama model (loopback-only by default, no paid online AI
calls) and invoke KiCad MCP tools directly:

```powershell
# List locally installed Ollama models
kicad-mcp-chat --list-models

# Interactive chat with confirmation before file-modifying tool calls
kicad-mcp-chat --model qwen2.5:0.5b-instruct

# Single-prompt check
kicad-mcp-chat --model qwen2.5:0.5b-instruct --prompt "Call get_kicad_status and summarize the result."
```

Interactive commands: `/models`, `/model <name>`, `/tools`, `/clear`, `/quit`.
Use `--allow-remote-host` only if you explicitly want to connect to a non-local
Ollama host.

## Floating KiCad assistant panel and ActionPlugin

Launch the standalone always-on-top assistant window directly:

```powershell
kicad-mcp-ui --model qwen2.5:0.5b-instruct --workspace "D:\KiCadProjects"
```

The panel provides local Ollama model selection, `Always on top` toggle,
confirmation prompts before file-modifying tool calls (`Confirm edits`), and
quick-action buttons (`KiCad Status`, `Run ERC`, `Run DRC`, `Clear Chat`).

To launch it from KiCad 10 PCB Editor's `Tools -> External Plugins` menu, copy
`kicad_plugin/kicad_mcp_assistant_plugin.py` into KiCad's scripting plugins
directory:

```powershell
Copy-Item .\kicad_plugin\kicad_mcp_assistant_plugin.py `
  "$env:USERPROFILE\Documents\KiCad\10.0\scripting\plugins\"
```

Set `KICAD_MCP_PYTHON` to `.venv\Scripts\pythonw.exe` if you install the plugin
outside this repository directory.

## Available tools

- `get_kicad_status`
- `search_symbols`
- `search_footprints`
- `search_kicad_docs`
- `search_project_documents`
- `calculate_ohms_law`
- `calculate_voltage_divider`
- `calculate_led_series_resistor`
- `calculate_rc_lowpass`
- `create_project`
- `auto_size_board_outline`
- `set_board_constraints`
- `add_component`
- `connect_component_pins`
- `mark_pin_no_connect`
- `label_component_pin`
- `add_net_label`
- `export_bom`
- `place_footprint`
- `run_erc`
- `run_drc`
- `export_manufacturing_files`
- `review_compliance`

The local assistant can call the circuit calculators during a design conversation.
They provide deterministic DC/first-order estimates, including a loaded divider
and component-tolerance bounds. They are not a SPICE engine and do not model
transistor behavior, switching transients, parasitics, thermal coupling, or PCB
layout effects; provide real datasheet limits and validate the complete circuit.

When `review_compliance` returns `needs_user_input`, the AI client should ask the
user the listed questions before making standards-specific design decisions.

## Version and release tracking

The package version is maintained in `pyproject.toml`; unreleased changes are
tracked in [CHANGELOG.md](./CHANGELOG.md). Use the annotated-tag and release
checklist in [RELEASING.md](./RELEASING.md). Do not tag an uncommitted or dirty
worktree.
