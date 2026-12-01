# KiCad MCP

A provider-neutral Model Context Protocol (MCP) server for assisting AI clients
with KiCad project creation, schematic edits, BOM export, starter PCB footprint
placement, and KiCad-native ERC/DRC checks. The AI model is supplied by the
connected MCP client; this server does not require Gemini, OpenAI, Anthropic,
Copilot, or other provider API keys.

## Scope and limitations

- Creates native KiCad project, schematic, and starter board files; adds symbols,
  connects schematic pins, assigns footprints, and places schematic-matched
  footprints on the PCB.
- Creates a configurable board outline (default 50 mm x 35 mm) with single-sided
  routing or an even 2-32 copper-layer stack. KiCad represents single-sided
  boards using its two-layer stack; keep routing on one copper side.
- Supports explicitly marking unused schematic pins as no-connect.
- Can place net labels directly on component pins.
- Places schematic-matched board footprints and assigns their pad nets when
  KiCad's `pcbnew` Python API and footprint libraries are available. Copper
  routing remains a manual step; the server does not autoroute.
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

With 24 GB RAM and 4 GB NVIDIA VRAM, start with a small causal model (around
0.5B parameters), sequence length 128, and the default low-rank adapter. The
example below uses Qwen2.5-0.5B-Instruct; review its model card and license
before use.
The exact fit depends on the base model and GPU memory already in use. The
trainer requires CUDA-enabled PyTorch plus the optional dependencies. Install
the CUDA-enabled PyTorch build selected for your NVIDIA driver from the
[PyTorch installation selector](https://pytorch.org/get-started/locally/), then:

```powershell
python -m pip install -e ".[training]"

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
KiCad design workflow; it does not train on user projects. A 4 GB GPU can still
run out of memory, so close other GPU-heavy applications. `kicad-mcp-train`
forces offline mode and never downloads model weights automatically; obtain and
verify the base model directory separately beforehand.
The base model retains its original general pretraining; KiCad-only training
data does not erase that knowledge. Keep the assistant's system prompt scoped to
KiCad and use local documentation retrieval to ground API details.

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
- `create_project`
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

When `review_compliance` returns `needs_user_input`, the AI client should ask the
user the listed questions before making standards-specific design decisions.
