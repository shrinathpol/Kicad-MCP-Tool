Your current `Kicad-MCP-Tool` architecture already solves the hardest philosophical problem in AI EDA: decoupling probabilistic language reasoning from deterministic geometry (`2.54 mm` grid snapping, Manhattan routing, closed-loop `kicad-cli` ERC/DRC validation).

Moving from a strong prototype (80-component placed board) to a production-grade AI EDA platform on a **Windows 11 / KiCad 10.0.8 / GTX 1650 (4 GB VRAM) / 24 GB RAM** workstation requires solving six concrete bottlenecks. Below is the prioritized engineering roadmap and technical architecture for each.

---

## Priority Roadmap (Impact vs. Engineering Effort)

| Phase | Upgrade Track | Why Prioritize Here | Target Outcome |
| --- | --- | --- | --- |
| **Phase 1 (Immediate)** | **Model Upgrade + Tool-Filtered Agent Router** (`qwen3.5:2b` / `4b` + KV quant) | Eliminates `0.5B` tool-call failures immediately without changing hardware

 | Reliable multi-step MCP execution + native vision inside 4 GB VRAM |
| **Phase 2 (Core Spine)** | **KiCad 10 IPC API (`kipy`) Migration** | SWIG `pcbnew` is formally deprecated and removed in KiCad 11 | Live in-memory edits, single-step Undo commits, zero Windows file locks

 |
| **Phase 3 (Layout Engine)** | **Hybrid Placement + Routing + IPC Zones/Via Stitching** | Closes the biggest workflow gap (`unconnected=190` manual copper routing)

 | End-to-end auto-routed, zone-poured, DRC-clean boards |
| **Phase 4 (Library Engine)** | **Datasheet-to-JSON → `KicadModTree` + CadQuery Pipeline** | Removes reliance on pre-installed libraries for modern QFN/BGA/RF parts

 | Zero-hallucination KLC symbols, IPC-7351B footprints, aligned `.STEP` models |
| **Phase 5 (Verification)** | **`ngspice` Batch Sim + IPC-2221 Audit + VLM Visual Critic** | Catches electrical instability, undersized traces, and silkscreen overlap ERC/DRC miss

 | Automated electrical, thermal, and visual sign-off |
| **Phase 6 (Training & Scale)** | **Contrastive ERC/DRC DPO + LoRA-to-GGUF + Opt-In BOM Layer** | Turns real failure logs into permanent model capability without losing offline privacy

 | Domain-specialized offline weights + optional MPN/fab rule-pack connectors |

---

## 1. KiCad 10 Official IPC API (`kicad-python` / `kipy`) Migration

Because KiCad has formally deprecated in-process SWIG bindings (`import pcbnew`) and removes them completely in KiCad 11, migrating `pcbnew_bridge.py` to `kicad-python` (`kipy`) is mandatory for forward compatibility and eliminates your Windows file-locking retry hacks.

### Transport & Architecture on Windows 11

* **Protocol:** KiCad 10 communicates over Nanomsg Next Generation (`pynng`) using Protobuf v3 schemas (`api.proto`, `board.proto`, `board_types.proto`).
* **Windows Endpoint:** Uses per-instance Windows named pipes (`\\.\pipe\kicad-api-<PID>`), eliminating disk reloads and Windows Defender `PermissionError` lock contention.

* **Atomic Transactions (Undo Safety):** Wrap every MCP mutating batch inside `commit = board.begin_commit()` → `board.create_items(...)` / `board.update_items(...)` → `board.push_commit(commit)` (or `board.drop_commit(commit)` on validation failure). Every AI layout pass collapses into a single `Ctrl+Z` undo step in KiCad.
* **Single Connection + `AS_BUSY` Resilience:** KiCad processes IPC requests synchronously on its main GUI event loop. Maintain **one singleton `kipy.KiCad` client** inside your FastMCP server (never open concurrent sockets) and implement exponential backoff when KiCad returns `AS_BUSY` (for example, while a modal dialog, interactive move, or zone refill is active).

### Operational Split: IPC API vs. `kicad-cli` / S-Expression Editing

KiCad 10's IPC API requires a running KiCad GUI with `Preferences → Plugins → Enable KiCad API` checked; headless `kicad-cli api-server` does not arrive until KiCad 11. Use a **dual-mode backend** (`LiveIPCBackend` when a KiCad pipe is detected, falling back cleanly to `HeadlessFileBackend` for CI/batch scripts like `build_ble_speaker_20w.py`):

| Capability | KiCad 10 IPC API (`kipy`) | `kicad-cli` / S-Expression (`kicad-sch-api`) |
| --- | --- | --- |
| **Live PCB Inspection & Selection** | Full support: `get_items_by_net`, `get_items_by_netclass`, `get_selection`, `BoardStackup`, `BoardDesignRules` | Static file read only; no live selection context |
| **PCB Mutations (Footprints, Tracks, Vias, Zones)** | Full transactional in-memory support (`create_items`, `refill_zones`, `ViaStitchArea`, `TuningPattern`) | Fallback only when KiCad GUI is closed |
| **Schematic Inspection & Live Context** | Read/query support in KiCad 10 (`Schematic`, `SchematicHierarchy`, `SheetInstance`, `SchematicSymbol`, `LocalLabel`/`GlobalLabel`) | Authoritative for headless bulk schematic synthesis & `auto_fix_schematic` |
| **ERC / DRC / Manufacturing Exports** | Supports job triggers (`GerberExportSettings`, `DrillExportSettings`, `SvgExportSettings`) | Keep `kicad-cli sch erc` and `kicad-cli pcb drc --schematic-parity` as the canonical CI/CD & gating engine

 |
| **Project Bootstrapping (`.kicad_pro`, `.kicad_dru`)** | Cannot create an unopened project from scratch | Stay on direct JSON/S-expr writers in `core.py`

 |

**UX Integration Win:** When the user clicks a component or net in KiCad 10 and opens your floating `KiCad AI` bubble, inject `board.get_selection()` directly into the prompt context ("User currently has `U2 (ESP32-WROOM-32)` and net `RF_ANT` selected")—eliminating tedious reference typing.

---

## 2. Automated PCB Placement, Routing & Copper Pour Engine

### A. Autorouter Selection (Do Not Use OrthoRoute)

* **Skip OrthoRoute:** Although OrthoRoute uses KiCad 10's IPC API and CUDA, its own benchmarks report only a **1% clean-pass rate** on synthetic boards (D2) and a **2% clean-pass rate** across 99 open-source boards (D3-A). Its maintainers explicitly warn it is *not* a general-purpose PCB autorouter—it is built strictly for massive regular backplanes and dense BGA Manhattan lattices, and requires large GPU VRAM.
* **Primary Engine — Freerouting (Local Headless / IPC JSON Mode):** Freerouting remains the benchmark open-source topological/rip-up-and-reroute router. Modern Freerouting supports a **local-only REST API (`127.0.0.1`)** that accepts native KiCad JSON board data extracted directly via `kipy` (bypassing Specctra `.dsn`/`.ses` rule loss, such as copper-to-edge clearances), plus a headless CLI and local MCP server (`@freerouting/freerouting-mcp-server`).
* **Secondary Engine — `KiCadRoutingTools` (`drandyhaas/KiCadRoutingTools`):** An MIT-licensed **Python + Rust A* autorouter** built specifically for KiCad 9/10 that runs completely offline on CPU, dramatically outperforms OrthoRoute on real boards, and gives you fine-grained programmatic control over net ordering, differential pair routing, and incremental routing passes.

### B. Functional & EMI-Aware Component Placement Optimizer

LLMs cannot solve 2D continuous bin-packing directly. Build a deterministic MCP tool `optimize_placement(project_name, constraints)` in Python (`scipy.optimize` / `networkx`):

1. **Anchor Locking:** Fix board-edge and mechanical parts first (`USB-C`, barrel jacks, audio jacks, tactile switches, mounting holes, and RF module antenna overhang on the board edge).
2. **Functional Clustering:** Partition the schematic netlist into electrical domains (`Power_Switch`, `MCU_RF`, `Audio_Analog`, `User_IO`) using graph community detection or hierarchical sheet origin. Assign coarse bounding boxes to each cluster with explicit **EMI exclusion margins** (e.g., keep `LM2596` switching nodes and `TDA2050` power rails separated from `PCM5102A` analog outputs and `ESP32` RF keepouts).
3. **Sub-Cluster Force-Directed / Simulated Annealing:** Minimize weighted Half-Perimeter Wirelength (HPWL):

$$E = \sum_{n \in \text{Nets}} w_n \cdot \text{HPWL}(n) + \lambda_{\text{ov}} \sum \text{OverlapArea} + \lambda_{\text{decouple}} \sum d(\text{IC}_{\text{VDD}}, C_{\text{decouple}})$$

Assign high weights ($w_n \ge 10$) to bypass capacitors (`C_decouple` forced within `2–3 mm` of its target IC power pin), crystal load circuits, and buck converter hot loops (`VIN → SW → L → COUT → GND`).

### C. Automated Copper Pours, Via Stitching & Controlled Impedance

Implement these deterministically over `kipy` rather than relying on the autorouter:

* **Copper Zones (`GND` / `Power`):** Create `Zone` objects via `kipy` on `In1.Cu` (solid unbroken `GND` on 4-layer boards) and `F.Cu`/`B.Cu` (2-layer pours), with automatic antenna keepout `RuleArea` cutouts across all copper layers. Call `board.refill_zones(block=True)` before running DRC.

* **Via Stitching & RF Via Fencing:** KiCad 10's IPC API exposes native `ViaStitchArea`, `ViaStitchGridSettings`, and `ViaStitchGuardSettings` types. Compute stitch spacing deterministically from the highest operating frequency ($\le \lambda / 20$, typically `2.0–3.0 mm` pitch for `2.4 GHz` BLE/Wi-Fi) and fence both sides of `RF_50Ohm` microstrip/CPWG traces.
* **Controlled Impedance (`50 Ω` RF / `90 Ω` USB Diff Pairs):** Read actual dielectric thickness $h$, copper thickness $t$, and $\varepsilon_r$ directly from KiCad 10's `BoardStackup` / `BoardStackupDielectricProperties` via `kipy`. Solve Hammerstad–Jensen microstrip / Wadell CPWG / coupled-microstrip equations in Python, write the exact trace width and differential gap into `.kicad_pro` Net Classes (`RF_50Ohm`, `USB_90Ohm_Diff`), and enforce them prior to invoking `KiCadRoutingTools` or Freerouting.

---

## 3. Parametric Datasheet-to-Symbol & IPC-7351B Footprint Pipeline

Never ask an LLM to emit raw S-expressions for custom parts. Split the workflow into three strictly gated stages:

```text
[Local PDF Datasheet]
        │
        ▼ (Stage 1: Structured Extraction)
Docling (TableFormer) + Qwen3.5:2b (Cropped Mechanical Drawing OCR)
        │
        ▼ (Stage 2: Deterministic Validation)
Pydantic Schema (PinoutJSON + PackageDimJSON) + Cross-Check Invariants
        │
        ▼ (Stage 3: Parametric Code Generation + Verification)
Python .kicad_sym Builder + KicadModTree (IPC-7351B) + CadQuery (.STEP)
        │
        ▼
KiCad Library Convention (KLC) Validator + Render Preview for Human Sign-Off

```

### Stage 1: Offline PDF & Drawing Extraction (Fits in 4 GB VRAM)

* **Pin Tables:** Use **IBM Docling** (default CPU/light-GPU pipeline with its two small specialized models: layout/table detection + grid reconstruction). Docling preserves merged cells and multi-page pin tables far better than raw `pypdf` text dumps and needs negligible VRAM.
* **Package Mechanical Drawings:** Identify pages containing keywords (`Package Outline`, `Recommended Land Pattern`, `Tape and Reel`, `QFN`, `LQFP`, `SOT`), render those pages to 300 DPI PNG via `pypdfium2`, and query a local VLM (**`qwen3.5:2b`** or **`Qwen2.5-VL-3B`**) with a strict JSON schema asking for:
* View orientation (`TOP_VIEW` vs. `BOTTOM_VIEW` — explicit field to prevent mirrored QFN/BGA pads)

* Dimensions (`body_x`, `body_y`, `body_height`, `pitch_e`, `lead_width_b`, `lead_length_L`, `ep_x`, `ep_y`, `pin_count`, `pin1_quadrant`).

### Stage 2: Deterministic Invariant Checks (Anti-Hallucination Gate)

Before generating any file, a Pydantic validator enforces hard physical invariants:

* Every pin number `1..N` (plus `EP` / `N+1` if exposed pad exists) must appear **exactly once**—no missing or duplicated pin numbers.
* Pin count in the extracted pin table must equal the mechanical drawing pin count.
* Electrical pin types (`power_in`, `power_out`, `input`, `output`, `bidirectional`, `passive`) are inferred via deterministic regex rules on pin names (`VDD|VCC|VBAT` → `power_in`, `GND|VSS|EP` → `power_in`, `SDA|SWDIO|IO\d+` → `bidirectional`) rather than unconstrained LLM guessing.
* If `view_orientation == "BOTTOM_VIEW"`, apply an explicit horizontal mirror transform (`x -> -x`) before converting to top-view IPC-7351B coordinates.

### Stage 3: Parametric Generation & KLC Verification

* **Footprints (`KicadModTree`):** Feed `PackageDimJSON` into **`KicadModTree`** (`kicad-footprint-generator`) applying IPC-7351B fillet goals ($J_T$, $J_H$, $J_S$) for Density Level A/B/C:
* Auto-segment exposed thermal pad solder paste into a `2×2` or `3×3` windowpane array targeting **55–65% paste coverage**.

* Apply NSMD (Non-Solder-Mask-Defined) mask clearance, `0.25 mm` courtyard excess, silkscreen clipped cleanly outside pads with an explicit Pin 1 chamfer/dot, centroid origin (SMT) or Pin 1 origin (THT), and optional IPC-4761 Type VII thermal via grid (`0.3 mm` drill / `0.6 mm` pad, tented/plugged).

* **3D Models (CadQuery):** Reuse the exact same `PackageDimJSON` to generate an aligned `.STEP` model via **CadQuery**, automatically referencing it inside the `.kicad_mod` `(model ...)` block so KiCad's 3D viewer verifies Pin 1 alignment visually.
* **Symbols (`.kicad_sym`):** Generate functional-group multi-unit symbols (`Unit A: Power/GND`, `Unit B: Interfaces/GPIO`, `Unit C: RF/Analog`) snapped strictly to `2.54 mm` (`100 mil`) with inputs on the left, outputs on the right, power rails on top, and GND on bottom. Run KiCad's official `klc-check` scripts as a hard gate before saving to the project library.

---

## 4. Local Offline Models, 4 GB VRAM Tuning & LoRA-to-Ollama Pipeline

### A. Best Offline Models for GTX 1650 (4 GB VRAM) + 24 GB RAM

Moving beyond `qwen2.5:0.5b-instruct` is the single largest quality jump available to you.

| Model (Ollama Tag) | Footprint (`Q4_K_M`) | Capabilities | Fit on GTX 1650 (4 GB) + 24 GB RAM | Recommended Role |
| --- | --- | --- | --- | --- |
| **`qwen3.5:2b`** | ~2.7 GB | Unified Vision + Text, native MCP tool calling, thinking mode, 256K ctx, Apache 2.0 | **100% GPU resident** with ~1.3 GB left for `num_ctx=8192` KV cache + KiCad OpenGL | **Primary real-time agent + VLM layout/datasheet critic** |
| **`qwen3.5:4b`** | ~3.3–3.5 GB | Significantly stronger multi-step reasoning, spatial planning, vision, tool calling | Fits ~85–100% on GPU with quantized KV cache; minor overflow cleanly absorbed by 24 GB RAM | **Deep Architect / Complex ERC-DRC Debug mode** |
| **`qwen2.5-coder:3b`** | ~2.0 GB | Fast Python/CadQuery/SPICE script synthesis | 100% GPU resident, very high tokens/sec | **Dedicated code/script generator** (e.g., `KicadModTree`, `ngspice` decks) |

**Mandatory Ollama Environment Tuning for 4 GB VRAM:**
Set these in your Windows environment (or launch wrapper for `ollama serve`) to cut KV cache VRAM consumption by 50–75% at `num_ctx 8192`:

```powershell
setx OLLAMA_FLASH_ATTENTION "1"
setx OLLAMA_KV_CACHE_TYPE "q8_0"       # Use q4_0 if running qwen3.5:4b alongside KiCad 3D viewer
setx OLLAMA_MAX_LOADED_MODELS "1"      # Prevent two models fighting over 4 GB VRAM
setx OLLAMA_KEEP_ALIVE "5m"            # Free VRAM cleanly when idle in KiCad

```

*(Note: On GTX 1650 Turing SM 7.5, verify `OLLAMA_FLASH_ATTENTION=1` with a quick benchmark; if Turing kernel overhead appears on `q8_0`, `llama.cpp` still supports FlashAttention on Turing, and `q8_0` KV cache requires FlashAttention enabled.)*

### B. Clean Reproducible LoRA-to-Ollama Workflow

You currently have a PEFT adapter in `models/kicad-adapter` that Ollama is not using. You have two clean paths into Ollama:

1. **Path A — Dynamic LoRA Attachment (Fastest iteration during training):**
Ensure your LoRA target modules cover attention + MLP projections (`q_proj`, `k_proj`, `v_proj`, `o_proj`, `gate_proj`, `up_proj`, `down_proj`) and **do NOT target `lm_head**` (which fails in `llama-export-lora` / adapter loading). Convert the SafeTensors adapter directly with `llama.cpp`:

```powershell
python llama.cpp/convert_lora_to_gguf.py models/kicad-adapter --outfile models/kicad-lora-f16.gguf --outtype f16

```

Reference it directly in `models/Modelfile.kicad-offline`:

```dockerfile
FROM qwen3.5:2b
ADAPTER ./kicad-lora-f16.gguf
PARAMETER num_ctx 8192
PARAMETER temperature 0.1

```

1. **Path B — Full Merge + Re-Quantize (Best runtime throughput & distribution):**
Never call `merge_and_unload()` on a 4-bit quantized base model (it introduces severe dequantization drift). Instead, load the **FP16/BF16 base weights on CPU RAM** (you have 24 GB RAM—plenty for a 2B–4B FP16 model), merge the PEFT adapter on CPU, export via `convert_hf_to_gguf.py`, and quantize to `Q4_K_M` via `llama-quantize` before importing into Ollama.

### C. Contrastive Compiler-Feedback Dataset (SFT → DPO)

Causal LM training over 82 markdown chunks (`train_loss: 3.7873`) only memorizes prose—it does not improve tool-call schemas or ERC/DRC self-healing. Upgrade `src/kicad_mcp/training.py` to generate **trajectory-level compiler-verified datasets**:

1. **Stage 1 — Tool-Call SFT (Structured JSONL):**
Build 500–2,000 synthetic + real-board multi-turn traces (`system`, `tools`, `user`, `assistant_tool_call`, `tool_response`, `assistant_final`) using your own deterministic build scripts (like `build_ble_speaker_20w.py` and reference GitHub boards) as ground truth. Mask loss on everything except `assistant` tokens.
2. **Stage 2 — Automated Fault-Injection + DPO Pairs (`trl.DPOTrainer` with 4-bit QLoRA):**
Write a Python mutator that intentionally injects real EDA bugs into working schematics/PCBs (swapped TX/RX, missing `PWR_FLAG`, diagonal wires, overlapping `#PWR` symbols, `0402` resistor on a `3A` rail, mirrored QFN footprint, broken ground return under RF line) and executes `kicad-cli sch erc` / `pcb drc`.

* **Prompt:** User request + current board state + raw ERC/DRC JSON violation.
* **Rejected (`y_l`):** A hallucinated fix, wrong tool arguments, or a fix that leaves non-zero ERC/DRC errors.
* **Chosen (`y_w`):** The exact sequence of MCP tool calls verified by `kicad-cli` to yield `violations == 0`.

---

## 5. Closed-Loop Verification, Simulation & Visual Layout Critic

### A. Automated `ngspice` Batch Simulation

KiCad 10 bundles `ngspice` natively. Wrap it in two new MCP tools (`export_spice_netlist` and `run_spice_sim`) without needing heavy third-party GUI tooling:

* **Sub-Circuit Extraction:** Export the schematic SPICE netlist (`kicad-cli sch export netlist --format spice`) or build targeted sub-circuit `.cir` decks programmatically (using a lightweight wrapper like `py4spice` or direct `subprocess` calls to KiCad's bundled `ngspice` executable).
* **Three Mandatory Automated Checks:**

1. **`.op` (DC Operating Point):** Verify voltage divider outputs (`VBAT_SENSE` stays strictly below MCU ADC `VREF_MAX`), check bias currents, and compute $P = V \cdot I$ across every resistor to flag wattage derating violations (e.g., `> 50%` of `0603` `0.1 W` rating).
2. **`.ac` (Frequency Sweep):** Verify RC anti-aliasing filters, audio coupling HPF corners, and Zobel network impedance flatness (`10 Hz – 100 kHz`).
3. **`.tran` (Transient):** Check power-rail soft-start inrush, buck converter output ripple, and RC reset pulse timing (`EN` / `NRST` delay).

### B. Deterministic IPC-2221 Thermal & Power Integrity Auditor

Add `audit_power_and_thermal(project_name, net_current_map_a)`:

* Queries every track segment and via on power nets (`+BATT`, `+5V`, `+3V3`, `VBUS`, motor/speaker outputs) via `kipy`, reads layer copper weight (`1 oz` / `2 oz`) from `BoardStackup`, and applies IPC-2221 cross-sectional area limits ($I = k \cdot \Delta T^{0.44} \cdot A^{0.725}$) plus via current-carrying capacity (`~0.5–1.0 A` per `0.3 mm` drill via).
* Reports exact offending track IDs (`KIID`), calculates DC voltage drop ($\Delta V = I \cdot R_{\text{trace}}$), and offers an auto-widen tool call.

### C. Hierarchical Multi-Sheet Schematic Authoring

Extend `server.py` to support KiCad hierarchical sheets whenever a design exceeds ~40 components:

* Add `create_hierarchical_sheet(parent_sheet, sheet_name, filename, x, y, w, h)` and `add_hierarchical_pin(sheet_name, pin_name, direction)` backed by KiCad 10's `SheetSymbol`, `SheetPin`, and `HierarchicalLabel` primitives.
* Standardize a 5-sheet template for complex boards (`00_Top_Architecture.kicad_sch`, `01_Power_BMS.kicad_sch`, `02_MCU_Comms.kicad_sch`, `03_Analog_PowerStage.kicad_sch`, `04_IO_Protection.kicad_sch`) so every sub-sheet stays visually clean on `A4`/`A3` with zero wire congestion.

### D. Visual VLM Layout Critic (Catching What ERC/DRC Miss)

ERC and DRC pass even when reference designators overlap pads, wires cross over text, or silkscreen is unreadable.

* Add `inspect_visual_layout(project_name, target="schematic" | "pcb_front" | "pcb_back")`:

1. Run `kicad-cli sch export svg` or `kicad-cli pcb export svg --layers F.Cu,F.SilkS,F.Fab,Edge.Cuts`.
2. Rasterize to tiled `1024×1024` PNG crops (full overview + dense component quadrants) using `resvg` / `cairosvg`.
3. Pass each crop to your already-loaded **`qwen3.5:2b`** vision encoder with a strict binary checklist prompt: *overlapping reference text, text crossing wires/pads, missing Pin 1 polarity dots, cramped decoupling cap placement, silkscreen clipping board edge*.
4. Return structured bounding-box coordinates and affected component references to `auto_fix_schematic` or `kipy` text placement.

---

## 6. Extensible Platform Architecture, Security & Multi-Agent Orchestration

### A. Strict Air-Gap Capability Boundary (Offline-First Security)

Keep offline privacy non-negotiable by enforcing two hard architectural walls:

* **Local-Only Core (`kicad_mcp.core`):** Hardcoded `127.0.0.1` binding for Ollama, Freerouting REST, and KiCad IPC named pipes. Zero outbound HTTP calls permitted inside core modules.

* **Opt-In Connector Layer (`kicad_mcp.connectors`):**
* Disabled by default (`allow_online_connectors: false` in user config + explicit lock badge in the floating `KiCad AI` UI).
* **Hybrid Offline-First MPN Database:** Instead of hitting external APIs on every BOM check, support downloading periodic **offline SQLite/Parquet part snapshots** (e.g., JLCPCB/LCSC basic & extended library dumps—typically ~150–300 MB compressed). This gives you instant, 100% offline MPN lookup, LCSC part numbers, package footprints, and basic-part PCBA cost optimization.
* **Live Opt-In API Plugins (DigiKey / Mouser / Octopart):** Only invoked when the user explicitly clicks *"Verify Live Stock & EOL"*, sending **only sanitized `(MPN, Manufacturer)` tuples**—never project names, netlists, schematics, or proprietary circuit topologies—through a strict domain allowlist.

### B. Declarative Fab DFM Rule-Packs (`.kicad_dru` + `.kicad_pro`)

Ship versioned JSON/YAML fabricator profiles (`profiles/jlcpcb_2L_std.json`, `profiles/jlcpcb_4L_jlc04161h.json`, `profiles/pcbway_4L.json`, `profiles/eurocircuits_class6.json`) containing:

* Exact stackup dielectric constants & prepreg heights (fed straight into your impedance calculator).
* Minimum trace/space, annular ring, BGA via-in-pad rules, silkscreen width/height, and solder mask dam clearances.
* An MCP tool `apply_fab_profile(project_name, fab_profile)` that writes both `.kicad_pro` design settings and custom `.kicad_dru` KiCad custom design rules (e.g., enforcing stricter `0.25 mm` clearance for `HIGH_VOLTAGE` or `BATT` nets and `0.5 mm` copper-to-edge clearance).

### C. Single-Model, Tool-Filtered Multi-Agent Orchestrator

Loading 26+ MCP tool schemas into a small local model degrades tool selection accuracy and eats thousands of KV-cache tokens. Do **not** load multiple LLMs simultaneously on a 4 GB GPU. Instead, implement a deterministic **Python State Machine Orchestrator** that routes through **one loaded `qwen3.5:2b` (or `4b`) instance** while dynamically swapping the system prompt and exposing **only 5–7 relevant MCP tools per phase**:

```text
[User Prompt]
      │
      ▼
1. ARCHITECT AGENT (Tools: 4 calculators, review_compliance, search_project_documents)
      │  Outputs: Verified 6-point checklist + Power/Thermal budget + Hierarchical Block JSON
      ▼
2. SCHEMATIC & LIBRARY AGENT (Tools: search_symbols/footprints, datasheet_to_lib, add_component,
      │                       connect_pins, attach_power, run_erc, auto_fix_schematic, run_spice_sim)
      │  Gate: ERC == 0 AND check_schematic_rules == True AND SPICE .op pass
      ▼
3. LAYOUT & RF/POWER AGENT (Tools: kipy_place_cluster, apply_fab_profile, calc_impedance,
      │                     run_freerouting / run_krt, create_zones_and_stitch)
      │  Gate: 100% routed (unconnected == 0) + zones refilled
      ▼
4. DFM & VISUAL VERIFIER AGENT (Tools: run_drc, audit_power_and_thermal, inspect_visual_layout,
                                export_bom, export_manufacturing_files)
      │  Gate: DRC == 0 AND IPC-2221 pass AND Visual VLM critic pass → Gerber/Drill/CPL export

```

**Why this unlocks 4 GB VRAM performance:** Cutting active tool definitions from ~26–40 tools down to 5–7 per stage reduces prompt token overhead by ~70%, cuts latency on GTX 1650 dramatically, and prevents the model from calling PCB routing tools while still fixing schematic ERC errors.

---

If you want to start implementing immediately, I can write either (1) the drop-in **`kipy` IPC bridge module** (`ipc_bridge.py`) with Windows named-pipe auto-discovery, atomic `begin_commit`/`push_commit` wrappers, and `AS_BUSY` retry logic to replace `pcbnew_bridge.py`, or (2) the **Tool-Filtered Multi-Agent Orchestrator + `qwen3.5:2b` Modelfile & Ollama tuning script**. Which track do you want to build first?
