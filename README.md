# KiCad MCP

A provider-neutral Model Context Protocol (MCP) server for assisting AI clients
with KiCad project creation, schematic edits, BOM export, starter PCB footprint
placement, and KiCad-native ERC/DRC checks. The AI model is supplied by the
connected MCP client; this server does not require Gemini, OpenAI, Anthropic,
Copilot, or other provider API keys.
Use Gemini, Claude, Copilot, or another model through an MCP-capable client;
the exact client configuration and model support depend on that client.

## Scope and limitations

- Creates native KiCad project, schematic, and starter board files.
- Creates a configurable board outline (default 50 mm x 35 mm).
- Adds library symbols, connects pins, labels nets, and exports a BOM.
- Supports explicitly marking unused schematic pins as no-connect.
- Can place net labels directly on component pins.
- Places schematic-matched board footprints and assigns their pad nets when
  KiCad's `pcbnew` Python API and footprint libraries are available. Copper
  routing remains a manual step; the server does not autoroute.
- Runs KiCad CLI ERC and DRC, including schematic parity checks, when
  `kicad-cli` is installed and on `PATH`.
- Exports Gerber and drill files only after KiCad DRC passes.
- Provides an EMC/regulatory review handoff that asks for target markets and
  standards instead of silently assuming them, plus an explicitly unassessed EMC
  design-review checklist.

ERC/DRC are design checks, not certification. EMC, electrical safety, radio,
environmental, and other compliance depend on product details and applicable
jurisdictions and may require qualified review and accredited laboratory tests.
The server must not claim that a design is compliant based solely on tool output.

## Install

Use Python 3.10 or later and KiCad 10.x for native ERC/DRC checks:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
```

Install KiCad 10.x separately. Add the directory containing `kicad-cli.exe` to `PATH`
to enable ERC/DRC; other major versions are rejected by the native-check tools.
For footprint placement, the server uses KiCad's bundled Python automatically
when its `bin` folder is on `PATH`; otherwise set `KICAD_PYTHON` to KiCad's
`python.exe`. Set `KICAD_FOOTPRINT_ROOT` to the directory containing KiCad
`*.pretty` footprint libraries. Set `KICAD_SYMBOL_DIR` if the KiCad symbol
libraries are in a nonstandard location.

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
        "KICAD_MCP_WORKSPACE": "D:\\KiCadProjects"
      }
    }
  }
}
```

Configure this server in any client that supports MCP stdio. The exact settings
file and model support vary by client.

## Available tools

- `get_kicad_status`
- `search_symbols`
- `create_project`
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
