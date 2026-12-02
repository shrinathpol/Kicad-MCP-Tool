# AI Hardware Failure Modes, Guardrails & EDA Symbol/Footprint Engineering Guide

## Part A: Common AI/LLM Failure Modes in Hardware & EDA Design

Hardware and PCB engineering require exact spatial geometry, strict electrical physics, and zero tolerance for hallucination. A single swapped pin or a 0.1 mm footprint offset can ruin a board spin.

### 1. Symbol Generation Mistakes
- **Hallucinated or Swapped Pin Numbers:** Mixing up pinouts across packages of the same IC (e.g., QFN-32 vs. LQFP-48) or inventing pins not in the datasheet.
- **Wrong Electrical Pin Types:** Assigning `Passive` to everything instead of `Power Input`, `Power Output`, `Bidirectional`, or `Input`, which blinds ERC and hides shorted power rails or floating inputs.
- **Missing Hidden Power/Ground Pins:** Omitting `EP` (Exposed Thermal Pad) or secondary `VDD`/`VSS` pins.
- **Off-Grid Pin Placement:** Placing pins off the standard 100 mil (2.54 mm) schematic grid, breaking wire connectivity.

### 2. Footprint Generation Mistakes
- **Top-View vs. Bottom-View Mirroring:** Generating mirror-image pads from bottom-view QFN/BGA/connector drawings, making Pin 1 and pad numbering backwards.
- **Confusing Package Dimensions with Pad Dimensions:** Using physical lead/body dimensions instead of recommended IPC-7351 land patterns, causing poor solder fillets or bridging.
- **Thermal Pad Solder Paste Errors:** Using 100% solid paste over a large exposed pad instead of a segmented windowpane (50-70% coverage), causing component float/tilt during reflow.
- **Silkscreen & Courtyard Violations:** Drawing silkscreen over copper pads or omitting the courtyard keepout boundary.
- **Pin 1 Orientation Errors:** Misaligning Pin 1 relative to IPC-7351 Zero Orientation standards, breaking automated Pick-and-Place (PnP) assembly.

### 3. Schematic Generation Mistakes
- **Missing Support Passives:** Omitting decoupling capacitors, I2C pull-ups, reset pull-ups, or crystal load capacitors.
- **Inverted Polarity & Feedback Loops:** Swapping `TX`/`RX`, reversing USB `D+`/`D-`, flipping diode/LED polarity, or swapping op-amp/buck feedback inputs.
- **Net Label Collisions & Typos:** Disconnecting nets via naming mismatches (`3V3` vs. `+3.3V` vs. `VCC_3V3`) or accidentally shorting local nets across sheets.
- **Voltage Domain Mismatches:** Connecting a 5V output directly to a non-5V-tolerant 3.3V MCU pin without a level shifter.
- **Obsolete or Non-Existent Part Numbers:** Specifying EOL, out-of-stock, or hallucinated MPNs.

### 4. PCB Layout & Routing Mistakes
- **Broken Return Paths:** Routing high-speed signals (SPI, USB, RF) over splits in the ground plane.
- **Impedance & Differential Pair Errors:** Inconsistent widths, gaps, or length matching on 50 Ohm RF or 90 Ohm USB differential pairs.
- **Undersized Power Traces:** Routing high-current paths (battery, motor drivers, buck switch nodes) with default 0.25 mm signal traces.
- **Poor Component Placement (DFM/DFA):** Placing decoupling caps far from IC power pins, tall parts blocking connectors/screws, or inconsistent polarized orientations.
- **Clearance & Creepage Violations:** Ignoring IPC-2221 high-voltage spacing between mains/battery inputs and low-voltage logic.

### 5. Deterministic Guardrails for AI EDA Models
1. **Separate Extraction from Generation:** Never guess pinouts from memory; extract pin tables and land-pattern dimensions from datasheets or verified KiCad libraries into structured data first.
2. **Train on Negative Examples (Contrastive Data):** Pair broken vs. fixed schematics/footprints with the exact KiCad ERC/DRC error messages they trigger.
3. **Closed-Loop Validation:** Run every generated file through `kicad-cli sch erc`, `check_schematic_rules`, and `kicad-cli pcb drc` programmatically and fix every reported error.
4. **Enforce Geometry via Code:** Compute exact coordinates deterministically in Python rather than guessing raw `(xy ...)` coordinates.

---

## Part B: High-Level Engineering Guide — Schematic Capture, Symbol & Footprint Creation

### 1. Schematic Symbol Design Engineering
- **Standards & Grid Discipline:** Follow IEEE 315 / IEC 60617; place all pins on the 100 mil (2.54 mm) grid; standardize pin lengths (100 mil / 2.54 mm or 150 mil / 3.81 mm).
- **Signal Flow Convention:** Left = inputs/controls/clocks; Right = outputs/status; Top = positive rails (`VCC`, `VDD`, `VBAT`); Bottom = ground (`GND`, `VSS`) and negative rails.
- **Pin Electrical Types (for ERC):** `Input`, `Output` (two outputs together trigger ERC error), `Bidirectional` (GPIO, `I2C_SDA`), `Tri-state`, `Passive`, `Power Input` (must be driven by `Power Output` or `PWR_FLAG`), `Power Output`, `Open Collector`/`Open Drain` (needs pull-up), `No Connect (NC)`.
- **Multi-Unit & Complex Symbols:** For >64-pin ICs, group functionally and split into logical sub-units (`Power & Reset`, `GPIO`, `RF & Clocks`, `Debug/JTAG`); use KiCad active-low overbar notation (`~{RESET}`, `~{CS}`).
- **Mandatory Symbol Metadata:** `Reference`, `Value`, IPC-compliant `Footprint`, `Datasheet`, `MPN`, and `Manufacturer`.

### 2. High-Level Schematic Design Architecture
- **Flat vs. Hierarchical:** Flat for <30 components (1-2 sheets); hierarchical root block diagram + sub-sheets (`Power_Management.kicad_sch`, `MCU_Core.kicad_sch`, `RF_Frontend.kicad_sch`, `Sensors.kicad_sch`) for complex systems. Use hierarchical labels/pins for interfaces and reserve global power symbols for system rails.
- **Wiring, Buses & Net Naming:** Left-to-right flow; **no 4-way junctions** (stagger T-junctions); consistent differential pair suffixes (`USB_D_P`/`USB_D_N` or `ETH_TX+`/`ETH_TX-`); group parallel lines into buses (`DATA[0..7]`).
- **DFT & Reliability:** Mark optional parts `DNP` (Do Not Populate) for Pi-matching/debug placeholders; annotate voltage divider formulas, max rail currents, impedance targets (50 Ohm / 90 Ohm), and critical placement notes.

### 3. Footprint (Land Pattern) Design Engineering
- **IPC-7351 Density Levels:** Level A (Most/hand-solder/harsh), Level B (Nominal/standard SMT reflow default), Level C (Least/HDI/wearables).
- **Essential KiCad Footprint Layers:**
  1. `F.Cu`/`B.Cu`: conductive pads.
  2. `F.Mask`/`B.Mask`: prefer NSMD (+0.05 to +0.075 mm expansion) for SMT/BGA reliability; SMD only for very fine-pitch BGA pad retention.
  3. `F.Paste`/`B.Paste`: 1:1 or -0.02 mm on standard pads; **50-70% segmented windowpane** on QFN/DFN exposed thermal pads.
  4. `F.SilkS`/`B.SilkS`: 0.12-0.15 mm line width, >= 0.15 mm clearance from solder mask openings (never over exposed pads), clear Pin 1 indicator.
  5. `F.Fab`/`B.Fab`: nominal physical body outline + chamfer/dot Pin 1 for assembly drawings.
  6. `F.CrtYd`/`B.CrtYd`: strict mechanical keepout boundary (0.25-0.5 mm outside body/pads) for DRC collision checks.
- **Pad Geometry & Soldering Physics:**
  - Rounded-rectangle pads (25% corner radius, max 0.25 mm) for fine-pitch QFP/QFN/SOIC stencil paste release.
  - Origin placement: SMT = exact body **centroid** for PnP; THT = **Pin 1**.
  - IPC-2222 THT drill sizing: Finished Hole Size = Max Lead Diameter + 0.20 to 0.25 mm; annular ring >= 0.15-0.25 mm (Pad >= Drill + 0.5 mm).
  - Thermal vias in exposed pads: 0.3 mm drill / 0.6 mm pad on 1.0-1.2 mm pitch, tented or plugged/capped (IPC-4761 Type VII) to prevent solder wicking.
- **3D Models:** Attach aligned `.STEP` models matching `F.Fab` and Pin 1 for MCAD enclosure checks.

### 4. KiCad S-Expression File Formats & Verification Pipeline
- File formats: `.kicad_sym` (symbols), `.kicad_mod` inside `.pretty` (footprints), `.kicad_sch` (schematics), `.kicad_pcb` (layouts).
- Verification pipeline before production release:
  1. **Pin-to-Pad Mapping Audit** against datasheet pinout and footprint pads.
  2. **Pin 1 Orientation Check** (IPC-7351 zero-orientation, Top-Left for QFP/QFN/SOIC/BGA).
  3. **1:1 Print Test** with physical connectors/switches/RF modules.
  4. **Automated Linting** (KLC `check_symbol.py`/`check_footprint.py` + `check_schematic_rules` + `run_erc` + `run_drc`).
