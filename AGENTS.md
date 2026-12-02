# KiCad Workspace Rules (Antigravity + MCP + Offline Models)

All KiCad schematic and PCB tasks inside this workspace MUST strictly follow these rules:

## 1. Offline-First & Scope Discipline
- Keep schematic/PCB generation, ERC/DRC checks, and local inference offline on localhost by default.
- External datasheet searches or live BOM stock/pricing lookups must remain separate and opt-in.
- Search supplied datasheets (`search_project_documents`), installed KiCad symbol/footprint libraries (`search_symbols`, `search_footprints`), and explicit manufacturer capability rules before choosing ratings or DRC limits.

## 2. Think & Ask Before Designing (Pre-Design Checklist)
Before creating a project or placing components, review all subsystems with the user and confirm missing choices so essentials are never forgotten:
1. **Power source & physical power control:** Battery chemistry/cells/voltage, BMS & CC/CV charger strategy, USB-C / DC-in, ORing diodes, fuses, and a **physical power button/switch**.
2. **Core MCU / radio & coding interface:** USB-C UART bridge or SWD, `BOOT`/`RESET` tactile switches, status LED.
3. **Main functional stage:** Channel topology, target wattage, external Hi-Fi I2S DAC vs. internal DAC, speakers/loads.
4. **User controls & I/O:** Tactile buttons (Play/Pair, Vol+, Vol-, Mode), 3.5 mm AUX-in, RGB/music-sync LEDs or expansion headers.
5. **Protection & stability:** Fuses (`1812`), reverse-polarity/ORing Schottky diodes (`SMB`/`SMA`), USB ESD protection (`USBLC6-2SC6`), USB-C `5.1k` `CC1`/`CC2` resistors, and output Zobel stability networks on power amplifiers.
6. **Mechanical, PCB & compliance:** Enclosure dimensions, `M3` corner mounting holes, copper layer stack (1 or even 2–32 layers), fabricator DRC minima (`set_board_constraints`), and target-market standards (`review_compliance`).

## 3. Schematic Clarity, Wire Standard & Zero-Overlap Rules
- **Standard wire width & geometry:** Always draw schematic wires using **90-degree orthogonal (horizontal/vertical Manhattan)** segments with KiCad's standard schematic wire width (`stroke_width=0` → `(width 0) (type default)`, `6 mil` / `0.1524 mm`). Never draw diagonal or 45° wires.
- **No overlapping elements:** Never overlap components, wires, Reference/Value text, net labels, or power symbols. Keep everything cleanly inside the schematic page boundary; use **A3/larger** paper or additional sheets whenever needed.
- **Component & text orientation:** Rotate symbols so pins face signal/current flow and wires never cross symbol bodies. Keep passive Reference and Value text horizontal and outside symbol bodies, offset screw-terminal text cleanly above/below the body, and attach left-facing pin net labels with `rotation=180` on outward leftward wire stubs so labels never overwrite IC bodies or pin names.
- **Real KiCad global power symbols (not text labels):** Always use real KiCad global power symbols (`power:GND`, `power:+3V3`, `power:+5V`, `power:+BATT`, `power:VBUS`, `power:VCC`, `power:PWR_FLAG`) via `attach_power_symbol` with clean wire-stub offsets—never plain text labels for power/ground rails. Reserve net labels for cross-block signal buses, and provide a `PWR_FLAG` pair on each passive-fed power domain.
- **Single power symbol on merged / stacked pins (MANDATORY):** Audit every IC and connector for merged/stacked pins sharing the same coordinate (e.g., `ESP32-WROOM-32` `GND` pins `1, 15, 38, 39`; `USB-C` `GND` `A1, A12, B1, B12` and `VBUS` `A4, A9, B4, B9`; adjacent `PCM5102A` power/ground pins). Never place duplicate power/GND symbols on stacked or neighboring tied pins—use **one single shared power/GND symbol** per stacked/merged pin group.

## 4. Engineering SMD & THT Package Sizing
Size packages for real voltage, DC-bias capacitance derating, and power dissipation:
- `0603`: low-power logic signals, pull-ups/pull-downs, LED current-limit resistors, `3.3V`/`5V` decoupling caps.
- `0805`: audio AC coupling caps (`1uF`), `>=25V`/`50V` snubbers (`100nF`), status LEDs.
- `1206`: bulk MLCCs (`10uF`–`22uF`) and amplifier output Zobel resistors (`2.2R`).
- `SMB` / `SMA`: `3A` Schottky ORing & buck catch diodes (`SS34` = `D_SMB`), `1A` USB isolation diodes (`SS14` = `D_SMA`).
- `1812`: main supply fuses (`3A`).
- Radial THT (`D8mm`/`D10mm`/`D12.5mm`): high-voltage bulk and speaker output coupling electrolytics.

## 5. Proactive Design Review (Issues, Failure Probabilities & Fixes)
- Continuously analyze electrical, thermal, schematic-clarity, PCB keepout/courtyard/silkscreen DRC, EMI/RF antenna clearance, and Li-ion battery safety failure modes with likelihood/severity (**High / Medium / Low**) while designing.
- Fix schematic, package-sizing, ERC, and PCB placement DRC issues before handoff, and explicitly flag remaining manual work (copper trace/plane routing, `TO-220` heatsinking, external 4S BMS & CC/CV charger, and lab RF/EMC certification).

## 6. Multilayer, RF, Battery, Compliance & KiCad Reference (`docs/PCB_DESIGN_GUIDE.md`)
- Follow [PCB_DESIGN_GUIDE.md](./docs/PCB_DESIGN_GUIDE.md) for 4-layer stackups (L1 Signals/RF, L2 solid GND, L3 Power/GND, L4 low-speed signals, no routing over GND splits, via stitching), 50-Ohm RF microstrip/CPWG + Pi-matching + all-layer antenna keepouts + crystal guard rings, Li-ion PCM/NTC/reverse-polarity/fusing/IPC-2221 trace widths/thermal vias, IPC-2221/7351/A-610/RoHS/FCC/CE/WPC & BIS (India) + IEC 61000-4-2 ESD protection, KiCad Net Classes (`Default`, `Power`, `RF_50Ohm`, `DiffPair`), ERC/DRC violation remediation, and the pre-fabrication Gerber/drill/PCBA checklist.

## 7. AI EDA Guardrails, Symbol & Footprint Engineering (`docs/EDA_AI_FAILURE_MODES_AND_LIBRARY_GUIDE.md`)
- Follow [EDA_AI_FAILURE_MODES_AND_LIBRARY_GUIDE.md](./docs/EDA_AI_FAILURE_MODES_AND_LIBRARY_GUIDE.md): never hallucinate pinouts or footprints (verify against installed KiCad libraries/datasheets first), use 100 mil (2.54 mm) symbol grids with accurate ERC pin electrical types and `EP`/hidden power pins, avoid 4-way wire junctions, verify `TX`/`RX`, USB `D+`/`D-`, diode/LED polarity, op-amp/buck feedback polarity, voltage-domain level shifting, and support passives (decoupling, pull-ups, crystal load caps). For footprints, verify top-view IPC-7351B land patterns (never bottom-view mirrored), 50-70% windowpane solder paste on exposed thermal pads, NSMD mask, centroid origin (SMT) / Pin 1 origin (THT), IPC-2222 drill sizing, IPC-4761 Type VII thermal vias, and closed-loop validation via `check_schematic_rules`, `run_erc`, and `run_drc`.
