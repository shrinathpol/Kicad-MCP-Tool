# KiCad Design Rules (MCP Server + Offline Models)

All KiCad schematic and PCB workflows—whether invoked through the MCP server (`kicad-mcp`), the local Ollama chat/UI (`kicad-offline` / `kicad-mcp-chat` / `kicad-mcp-ui`), or offline LoRA-trained adapters (`kicad-adapter`)—MUST strictly follow these rules:

## 1. Offline-First & Scope Discipline
- Keep schematic/PCB generation, ERC/DRC checks, and local AI inference offline on localhost by default.
- External datasheet searches or live BOM stock/pricing lookups must remain separate and opt-in.
- Search supplied datasheets (`search_project_documents`), installed KiCad symbol/footprint libraries (`search_symbols`, `search_footprints`), and explicit manufacturer capability rules before choosing ratings or DRC limits.

## 2. Think & Ask Before Designing (Pre-Design Checklist)
Before creating a project or placing components, review all subsystems with the user and confirm missing choices so nothing essential is forgotten:
1. **Power source & physical power control:** Battery chemistry/cells/voltage, BMS & CC/CV charger strategy, USB-C / DC-in, ORing diodes, fuses, and a **physical power button/switch** (`SW_SPDT` / power switch).
2. **Core MCU / radio & coding interface:** USB-C UART bridge or SWD, `BOOT`/`RESET` tactile switches, status LED.
3. **Main functional stage:** Channel topology (mono/stereo/bridge), target wattage, external Hi-Fi I2S DAC vs. internal DAC, speakers/loads.
4. **User controls & I/O:** Tactile buttons (Play/Pair, Vol+, Vol-, Mode), 3.5 mm AUX-in, RGB/music-sync LEDs or expansion headers.
5. **Protection & stability:** Fuses (`1812`), reverse-polarity/ORing Schottky diodes (`SMB`/`SMA`), USB ESD protection (`USBLC6-2SC6`), USB-C `5.1k` `CC1`/`CC2` resistors, and output Zobel stability networks on power amplifiers.
6. **Mechanical, PCB & compliance:** Enclosure dimensions, `M3` corner mounting holes, copper layer stack (1 or even 2–32 layers), fabricator DRC minima (`set_board_constraints`), and target-market standards (`review_compliance`).

## 3. Schematic Clarity, Wire Standard & Zero-Overlap Rules
- **Standard wire width & geometry:** Always draw schematic wires using **90-degree orthogonal (horizontal/vertical Manhattan)** segments with KiCad's standard schematic wire width (`stroke_width=0` → `(width 0) (type default)`, `6 mil` / `0.1524 mm`). Never draw diagonal or 45° wires.
- **No overlapping elements:** Never overlap components, wires, Reference/Value text, net labels, or power symbols. Always keep everything cleanly inside the schematic page boundary; use **A3/larger** paper or additional sheets whenever A4 gets crowded.
- **Component & text orientation:**
  - Rotate symbols so pins face natural signal and current flow and wires never cross through symbol bodies (`D_Schottky` `180°` for left-to-right forward conduction, `R`/`C`/`Fuse`/`L` `270°` for pin 1 left → pin 2 right).
  - Keep passive Reference and Value text horizontal and cleanly outside symbol bodies (`_position_passive_text`), and offset screw-terminal labels cleanly above/below the symbol.
  - Attach left-facing pin net labels with `rotation=180` on outward leftward wire stubs so labels never overwrite IC bodies or pin names.
- **Real KiCad global power symbols (not text labels):**
  - Always use real KiCad power symbols (`power:GND`, `power:+3V3`, `power:+5V`, `power:+BATT`, `power:VBUS`, `power:VCC`, `power:PWR_FLAG`) via `attach_power_symbol` with clean wire-stub offsets—never plain text labels for power/ground rails. Reserve net labels for cross-block signal buses.
  - Keep a clean `PWR_FLAG` pair on each passive-fed power domain so ERC never reports `power_pin_not_driven`.
- **Single power symbol on merged / stacked pins (MANDATORY):**
  - Before and after wiring, check every IC and connector for stacked/merged pins sharing the same schematic coordinates (for example, `ESP32-WROOM-32` `GND` pins `1, 15, 38, 39`; `USB_C_Receptacle_USB2.0_16P` `GND` pins `A1, A12, B1, B12` and `VBUS` pins `A4, A9, B4, B9`; adjacent `PCM5102A` power/ground pins).
  - Never place duplicate `GND`, `VBUS`, `+3V3`, or other power symbols on stacked pins or crowded neighboring pins—tie neighboring same-rail pins together with clean orthogonal wires and attach **one single shared power/GND symbol** per stacked/merged pin group.

## 4. Engineering SMD & THT Package Sizing
Size packages for real voltage, DC-bias capacitance derating, and power/thermal stress rather than defaulting everything to `0603`:
- `0603`: low-power logic signals, pull-ups/pull-downs, LED current-limit resistors, `3.3V`/`5V` decoupling caps.
- `0805`: audio AC coupling caps (`1uF`), `>=25V`/`50V` snubbers (`100nF`), status LEDs.
- `1206`: bulk MLCCs (`10uF`–`22uF` to reduce DC-bias loss) and amplifier output Zobel resistors (`2.2R`).
- `SMB` (`D_SMB`): `3A` Schottky ORing and buck catch diodes (`SS34`).
- `SMA` (`D_SMA`): `1A` USB power isolation diodes (`SS14`).
- `1812` (`Fuse_1812_4532Metric`): resettable/SMT main supply fuses (`3A`).
- Radial THT (`D8mm`/`D10mm`/`D12.5mm`): high-voltage bulk and output speaker coupling electrolytics.

## 5. Proactive Design Review (Issues, Failure Probabilities & Fixes)
- Continuously analyze electrical, thermal, schematic-clarity, PCB keepout/courtyard/silkscreen DRC, EMI/RF antenna clearance, and Li-ion battery safety risks with likelihood/severity ratings (**High / Medium / Low**) while designing.
- Fix schematic, package-sizing, ERC, and PCB placement DRC issues automatically before handoff, and explicitly flag remaining manual work (copper trace/plane routing, `TO-220` heatsinking, external 4S BMS & CC/CV charger, and lab RF/EMC certification).
