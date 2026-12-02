# KiCad MCP Tool - Deep Research and Advanced-Platform Brief

> **Purpose:** Give an AI research system enough verified repository context to produce a
> technically rigorous, implementation-ready roadmap for turning `Kicad-MCP-Tool` into
> a production-grade offline-first AI EDA platform for KiCad 10.

**Repository:** https://github.com/shrinathpol/Kicad-MCP-Tool

**Target environment:**

- Windows 11
- KiCad 10.0.x
- KiCad installation: `C:\Program Files\KiCad\10.0`
- Python 3.14.6 in `.venv`
- 24 GB RAM
- NVIDIA GTX 1650, 4 GB VRAM
- Ollama loopback service at `127.0.0.1:11434`
- Local default model: `kicad-offline`

**Research date:** 2026-12-02

---

## 1. Objective

Research and recommend the fastest defensible path to a professional KiCad AI
assistant that can:

1. Understand a complete engineering request and maintain design state.
2. Retrieve authoritative local data before generating symbols, footprints, or circuits.
3. Edit schematics and PCB objects safely through KiCad APIs or validated text updates.
4. Use deterministic geometry, netlist, ERC, DRC, SPICE, thermal, and visual checks.
5. Route or validate a PCB through a staged, human-supervised workflow.
6. Export a traceable design package with evidence, assumptions, violations, and unresolved risks.
7. Keep inference, project data, and standard generation offline unless the user opts into a specific external service.
8. Never present ERC, DRC, simulation, or AI output as regulatory or fabrication certification.

The research must prefer verifiable open-source approaches, stable APIs, and small local
models suitable for 4 GB VRAM. Vendor lock-in, silently invented ratings, hidden external
requests, and unbounded autonomous fabrication actions are out of scope.

---

## 2. Verified Project State

The repository currently provides:

- A local FastMCP server and 48 MCP tools.
- Schematic project creation and deterministic editing.
- KiCad 10 symbol and footprint discovery.
- 100 mil symbol-grid placement and Manhattan wire generation.
- Real global KiCad power symbols and merged/stacked-pin handling.
- PCB footprint placement and schematic net assignment through KiCad Python tooling.
- Board outlines, board constraints, DRC/ERC, BOM, and manufacturing export.
- KiCad 10 IPC status and live selection/board-summary tools.
- Copper-zone and stitching, placement optimization, and local autorouter integrations.
- Datasheet extraction and custom symbol/IPC-7351B footprint generation.
- KiCad-bundled `ngspice` netlist export and simulation.
- IPC-2221-oriented power/thermal auditing.
- Hierarchical sheet creation.
- Visual layout SVG/PDF rendering and optional local VLM critique.
- Fab profiles and offline BOM lookup, with opt-in live stock APIs.
- Contrastive DPO dataset generation.
- A loopback-only Ollama chat bridge and floating Tkinter UI.
- A KiCad 10 PCB Editor `ActionPlugin`.
- An offline CUDA QLoRA training pipeline.
- A local KiCad design-rules and failure-mode knowledge base.

The implementation must be treated as the source of truth. The research should inspect
the repository rather than assume that every future capability is already complete.

### Primary implementation files

- [`src/kicad_mcp/server.py`](/E:/Program/Kicad-MCP-Tool-main/src/kicad_mcp/server.py)
- [`src/kicad_mcp/agent_router.py`](/E:/Program/Kicad-MCP-Tool-main/src/kicad_mcp/agent_router.py)
- [`src/kicad_mcp/ollama_chat.py`](/E:/Program/Kicad-MCP-Tool-main/src/kicad_mcp/ollama_chat.py)
- [`src/kicad_mcp/ui_panel.py`](/E:/Program/Kicad-MCP-Tool-main/src/kicad_mcp/ui_panel.py)
- [`src/kicad_mcp/training.py`](/E:/Program/Kicad-MCP-Tool-main/src/kicad_mcp/training.py)
- [`src/kicad_mcp/settings.py`](/E:/Program/Kicad-MCP-Tool-main/src/kicad_mcp/settings.py)
- [`kicad_plugin/kicad_mcp_assistant_plugin.py`](/E:/Program/Kicad-MCP-Tool-main/kicad_plugin/kicad_mcp_assistant_plugin.py)
- [`KICAD_DESIGN_RULES.md`](/E:/Program/Kicad-MCP-Tool-main/KICAD_DESIGN_RULES.md)
- [`PCB_DESIGN_GUIDE.md`](/E:/Program/Kicad-MCP-Tool-main/PCB_DESIGN_GUIDE.md)
- [`EDA_AI_FAILURE_MODES_AND_LIBRARY_GUIDE.md`](/E:/Program/Kicad-MCP-Tool-main/EDA_AI_FAILURE_MODES_AND_LIBRARY_GUIDE.md)

---

## 3. Current 48-Tool Surface

### Core discovery, calculators, project and schematic tools

- `get_kicad_status`
- `calculate_ohms_law`
- `calculate_voltage_divider`
- `calculate_led_series_resistor`
- `calculate_rc_lowpass`
- `search_symbols`
- `search_footprints`
- `search_kicad_docs`
- `search_project_documents`
- `create_project`
- `add_component`
- `connect_component_pins`
- `attach_power_symbol`
- `mark_pin_no_connect`
- `label_component_pin`
- `add_net_label`
- `check_schematic_rules`
- `auto_fix_schematic`
- `run_erc`
- `set_board_constraints`
- `auto_size_board_outline`
- `place_footprint`
- `run_drc`
- `export_bom`
- `export_manufacturing_files`
- `review_compliance`

### KiCad live IPC tools

- `get_kicad_ipc_status`
- `get_live_selection`
- `get_live_board_summary`
- `refill_live_zones`
- `move_footprint_live`

### Layout, impedance and routing tools

- `calculate_controlled_impedance`
- `optimize_placement`
- `add_copper_zone_and_stitching`
- `run_local_autorouter`

### Datasheet and library generation tools

- `extract_datasheet_part_spec`
- `generate_custom_symbol`
- `generate_ipc7351_footprint`

### Verification and visual inspection tools

- `export_spice_netlist`
- `run_spice_sim`
- `audit_power_and_thermal`
- `create_hierarchical_sheet`
- `inspect_visual_layout`

### Fabrication and training tools

- `list_fab_profiles`
- `apply_fab_profile`
- `lookup_offline_part`
- `lookup_live_bom_stock`
- `generate_contrastive_dpo_dataset`

Research should identify tool overlap, missing primitives, unsafe combinations, transaction
boundaries, idempotency, rollback behavior, and which operations belong in stateless utility
tools versus stateful design-session tools.

---

## 4. Hard Engineering and Product Guardrails

These requirements are not optional for the proposed roadmap:

1. **Offline by default:** no hidden network use. External datasheet, API, stock, and
   standards lookup require explicit opt-in and a visible purpose.
2. **Evidence over memory:** pinouts, packages, ratings, footprints, and standards
   requirements must cite local libraries or supplied documents.
3. **Deterministic geometry:** 100 mil schematic placement grid, 90-degree Manhattan wires,
   KiCad default wire width, no duplicate overlapping segments, and clean text/property bounds.
4. **Real power objects:** use KiCad `power:*` symbols and one shared symbol for merged pins.
5. **Closed-loop verification:** run relevant linter, ERC, DRC, simulation, and visual checks
   after mutations. Never claim that pass/fail means regulatory or product certification.
6. **Human confirmation:** confirm destructive or externally visible actions and provide undo,
   preview, diff, and artifact-level rollback.
7. **No universal assumptions:** board size, stackup, trace width, impedance, clearance,
   enclosure, load, market, and component rating must come from supplied constraints or be
   explicitly marked unknown.
8. **Licensing and confidentiality:** pin repository ingestion, datasheets, standards, and
   model weight use to permitted sources. Record source revision and license.
9. **Resource awareness:** the reference machine has only 4 GB VRAM and should remain usable
   while KiCad is open.
10. **Traceability:** preserve tool calls, inputs, outputs, document citations, file hashes,
   and decisions needed to reproduce a design.

---

## 5. Deep Research Areas

## A. State Model and KiCad IPC Migration

Design an explicit design-session architecture:

- Project identity and workspace boundaries.
- Design intent and immutable requirements.
- Block/functional graph and net connectivity.
- Schematic state and PCB state.
- Selected objects and live editor context.
- DRC/ERC/SPICE/visual/checkpoint history.
- Human confirmation and undo/redo journals.
- Last-known source, hash, and change provenance.

Compare:

- KiCad IPC API for live board and selection operations.
- `kicad-cli` for ERC, DRC, and exports.
- `pcbnew` for operations unavailable through IPC.
- S-expression edits for tasks with no safe API primitive.
- Disk snapshots and KiCad save/reload behavior.
- KiCad IPC, schematics, and PCB transaction differences.
- Windows file-lock, save conflict, stale object, and unsaved-edit risks.

Produce a recommended capability matrix with these columns:

`operation | safest implementation | live API available | rollback | requires save/reload | failure mode | test`

Then propose a migration sequence that preserves existing MCP behavior and adds live mode only
where it is reliable.

## B. Schematic Authoring and Large-Design Scaling

Research:

- Hierarchical sheet creation and interface propagation.
- Bus and bus-member validation.
- Power-domain and PWR_FLAG invariants.
- Pin electrical types, hidden pins, and stacked pin deduplication.
- ERC-aware net naming and unresolved hierarchy labels.
- Part aliases and symbol variants.
- Property placement without KiCad GUI object collisions.
- Sheet bounds and 90-degree routing at A3/A2 or larger.
- Atomic multi-tool transactions and preview rendering.
- Automated repair ranking: safe fix, review fix, and manual fix.

Evaluate whether a deterministic schematic compiler or typed intermediate representation would
be safer than direct text/S-expression generation.

## C. Datasheet-to-Part-Model Pipeline

Build a proposed pipeline:

1. Discover exact MPN, manufacturer, package, and datasheet revision.
2. Render and OCR/enhance PDFs.
3. Extract tables, package drawings, pin tables, thermal tables, and application circuits.
4. Produce a typed JSON part model with units and extraction confidence.
5. Cross-check alternate names and units.
6. Require human review for ambiguous or low-confidence fields.
7. Generate a `.kicad_sym` or multi-unit symbol.
8. Generate an IPC-7351B `.kicad_mod`.
9. Validate pad count, pitch, courtyard, mask/paste, thermal pad, 3D model position, and KLC.
10. Re-render and compare geometry to source drawings.

Include:

- PDF and OCR failure handling.
- Table and diagram extraction with pypdfium2, OCR, vision models, or equivalent.
- Package naming and variants.
- MPN supersession and counterfeit/lifecycle concerns.
- Scanned datasheet support.
- Machine-readable part-spec schema and provenance.
- Rejection thresholds instead of silently guessing values.

## D. Placement, Routing and RF/Layout

Research and benchmark open-source and local options for:

- Ratsnest and congestion-aware placement.
- Thermal-aware placement.
- EMI/return-path-aware placement.
- Autorouting, push-and-shove, rip-up-and-reroute, and staged global routing.
- Copper zones and stitching.
- Differential pair, length tuning, and matched routing.
- 50-ohm microstrip/CPWG and 90-ohm USB routing.
- Via, plane, split, and keepout constraints.
- Board-edge, enclosure, mounting, connector, and mechanical keepouts.
- Return geometry from IPC-2221 and fabricator capabilities.

Do not assume FreeRouting or any router is legally distributable, API-stable, or suitable for
KiCad 10 without a complete license and integration review.

Recommend:

- Feasible MVP router.
- Professional staging model.
- Deterministic constraints that must enter KiCad before routing.
- Mechanical/thermal/RF/routing safety gates.
- When to stop and require manual KiCad routing.
- Repeatability and fair benchmark methodology.

## E. SPICE, Thermal and Electrical Verification

Evaluate integration of KiCad-bundled `ngspice` for:

- DC operating point.
- AC transfer/Bode response.
- Transient output and startup.
- Switching converter operating point and thermal stress.
- Worst-case resistor/capacitor tolerance.
- Monte Carlo if practical.
- Level shifting and logic thresholds.
- Protection and reverse-polarity behavior.
- Sensor/analog input range.
- Current limiting and inrush.
- Li-ion, BMS, charger, fuse, ORing, and USB-C checks.

Design thermal models without overstating certainty. Recommend which values require
manufacturer data sheets and which may use conservative engineering estimates.

## F. Visual and Geometric Quality Critic

Define a deterministic-plus-VLM review loop:

- KiCad CLI SVG/PNG/PDF rendering.
- Page and board bounds.
- Text, reference, value, net-label, and power-symbol collisions.
- Copper, courtyard, silkscreen, drill, paste, and 3D overlap checks.
- Ratsnest, assembly, and connector-obstruction checks.
- DFM and DRC-independent checks.
- Human-relevant layout review.
- Confidence and hallucination controls.
- Cropping, scale, and coordinate calibration.

The VLM should inspect images but must not invent electrical facts or approve an unresolved
violation.

## G. Offline Models and Agent Architecture

Compare 1.5B to 4B open-weight models for:

- MCP JSON validity.
- Tool selection and argument correctness.
- Long multi-turn state handling.
- KiCad-specific spatial reasoning.
- Symbol/footsymbol lookup behavior.
- Constraint adherence.
- Refusal and uncertainty calibration.
- Memory and token throughput on a 4 GB GPU.
- CPU fallback and hybrid offload.

Recommend a controller/orchestrator architecture:

- Architect agent: requirements, subsystem graph, risks.
- Schematic agent: symbols, nets, hierarchy.
- Layout agent: footprint placement and routing constraints.
- Verification agent: ERC, DRC, SPICE, thermal, visual review.
- DFM/fab agent: fabricator-specific exported rules.
- Repair agent: bounded compiler-feedback fixes.

Specify context budgets and when to use:

- Direct tool calls.
- Retrieval-augmented prompts.
- Fine-tuning/LoRA.
- Prompt caching.
- Stronger external opt-in models.

## H. LoRA, DPO and Evaluation Dataset

Design an auditable training pipeline for both:

- Tool-calling and workflow trajectories.
- Schematic/PCB repair examples.

Each record should contain:

- Input requirements and constraints.
- Project snapshot hashes.
- Ground-truth tool call or invalid action.
- KiCad ERC/DRC/SPICE/visual outcome.
- Human correction or compiler verdict.
- Source/license and exclusion status.
- Expected tool arguments and final result.
- Whether the record teaches code, geometry, or engineering judgment.

Include:

- Train/held-out/project-family separation.
- Leakage prevention.
- Repeated-project and repeated-part deduplication.
- DPO preference pairs for valid versus invalid fixes.
- GRPO-style reward or practical alternatives only if reproducible.
- Metrics that do not confuse next-token accuracy with circuit correctness.
- LoRA merge and GGUF conversion for Ollama.
- Base-model license and quantization compatibility.
- Catastrophic forgetting checks.
- Failure analysis and minimum acceptable benchmarks.

## I. BOM, MPN and Fab-Profile Ecosystem

Research:

- Offline SQLite lifecycle, alternates, and inventory.
- Live part-stock opt-in connectors.
- API terms, rate limits, geography, and key handling.
- Source attribution and freshness.
- Parametric alternates and substitution rules.
- Price versus availability versus lifecycle.
- JLCPCB, PCBWay, Eurocircuits, and DFM rule-pack formats.
- Differential fab profiles and stackups.
- Design package export for PCBA and contract manufacturers.

Define a strict connector contract:

- Network opt-in.
- Key storage outside repository.
- Schema and timeouts.
- Cache policy.
- Provenance.
- Fail-closed behavior.
- No silent alternate/MPN substitution.

## J. Security, Privacy and Reliability

Address:

- MCP tool authorization and mutating-tool confirmation.
- Path traversal and workspace confinement.
- Command injection and shell/process isolation.
- SSRF and external URL handling.
- Secret storage and redaction.
- Plugin loading and signed updates.
- Model prompt/tool-prompt injection in datasheets and projects.
- MCP resource access.
- Audit logs and tamper resistance.
- Crash recovery and transactional file writes.
- Windows Defender and file-lock handling.
- Atomic rollback and backup format.
- Telemetry default-off.
- Third-party license scanning.

---

## 6. Recommended Benchmark Suite

Propose and implement benchmarks in the following categories:

1. **Tool correctness:** valid JSON, correct MCP name, required fields, and tool availability.
2. **Schematic geometry:** 100 mil grid, Manhattan wires, standard width, no duplicates.
3. **Electrical topology:** correct pins, nets, power/ground, stacked pins, PWR_FLAG.
4. **ERC/DRC:** zero avoidable violations, correct handling of allowed exceptions.
5. **Symbol quality:** pin names/types, units, hidden power pins, package variants.
6. **Footprint quality:** KLC geometry, courtyard, paste, mask, thermal vias, centroid.
7. **Routing quality:** DRC, length, clearance, antenna, thermal, and impedance.
8. **Datasheet extraction:** exact MPN/package/rating with page-level citations.
9. **SPICE accuracy:** testable topology and tolerance for reference circuits.
10. **Visual critic:** precision/recall for overlap and assembly defects.
11. **Recovery:** rollback after a partial transaction or tool failure.
12. **Privacy:** no network traffic in offline mode.
13. **Hardware:** memory/VRAM/latency/throughput on the reference machine.
14. **Reproducibility:** identical input and tool versions produce a comparable artifact.
15. **Human review:** unresolved-risk surfacing and no overconfident completion language.

Suggested minimum report fields:

- KiCad and tool-version hashes.
- Test fixture hash and license.
- Dataset or project split.
- Pass/fail and violation details.
- VRAM/RAM/CPU usage.
- Wall time and tokens.
- Model and quantization.
- Failure category.
- Reproduction command.

---

## 7. Prioritized Roadmap Format

The answer should produce a phased roadmap, not a feature wishlist.

For every work package, specify:

- Problem statement.
- User-visible benefit.
- Architecture change.
- MCP tools added or changed.
- Dependencies and licenses.
- Implementation effort: `S`, `M`, `L`, or `XL`.
- Risk: `Low`, `Medium`, or `High`.
- Prerequisites.
- Incremental milestone.
- Automated acceptance tests.
- Manual acceptance review.
- Rollback strategy.
- Security/privacy impact.
- A confidence label with known unknowns.

Phase recommendations should include:

1. Stabilization and typed design state.
2. Live IPC and transaction/rollback.
3. Hierarchical schematic and symbol/footprint quality.
4. Datasheet extraction and verified part models.
5. Placement and constrained local routing.
6. SPICE, thermal, visual, and DFM verification.
7. Model benchmark, LoRA/DPO improvement, and 4 GB VRAM tuning.
8. Opt-in BOM/fab connectors.
9. Multi-agent orchestration and design-package export.

---

## 8. Required External Citations

When making claims, cite and date primary sources. Prioritize:

- Official KiCad 10 IPC API and KiCad CLI documentation.
- Official KiCad symbol/footprint library conventions and 3D model conventions.
- Official KiCad bundled Python/SPICE capabilities.
- KiCad source/distribution license and plugin licensing.
- IPC-7351B/7351C, IPC-2221/2222/4761, and applicable standards only for versions
  confirmed to be in scope.
- Ollama, llama.cpp/GGUF, PEFT, Transformers, and vLLM/llama.cpp model compatibility docs.
- Router and library licenses and exact versions.
- Local datasheet/manufacturer data sheets.
- Fabricator-published DFM rule documents supplied for a specific fab profile.

Distinguish:

- **Official source**
- **Independent benchmark**
- **Implementation assumption**
- **Unverified claim**

Do not copy copyrighted standard text into the repository. Summarize requirements and link or
record the licensed local source.

---

## 9. Questions the Deep Research Must Answer

1. Which KiCad 10 IPC operations are production-ready, and which must remain in
   `kicad-cli`, `pcbnew`, or S-expression editing?
2. What is the safest typed intermediate model for end-to-end schematic and PCB state?
3. How can live editor updates be made atomic and reversible on Windows?
4. What open-source autorouter stack is technically and legally suitable for KiCad 10?
5. What placement objectives and constraints are measurable enough to support safe MVP automation?
6. How should datasheet extraction represent uncertainty and manufacturer-page evidence?
7. Can a 1.5B-4B model reliably choose and call 48 MCP tools on 4 GB VRAM, and when should
   the system switch to a larger external opt-in model or a specialized model?
8. What is the most effective training data format: tool trajectories, contrastive repairs,
   DPO pairs, GRPO rewards, or hybrid supervision?
9. How should KiCad/Qwen/LoRA/Transformers/Ollama artifacts be versioned and reproducibly merged?
10. Which visual and simulation checks materially catch defects that ERC/DRC miss?
11. Which external part/fab integrations are worth implementing, and what privacy and legal
    boundaries should they enforce?
12. What is the minimum feature set for "reliable assisted EDA" versus a credible
    "production design tool" claim?

---

## 10. Non-Negotiable Final Deliverable Format

The research response must include:

1. Executive technical summary.
2. Architecture recommendation with a diagram and component boundaries.
3. Capability matrix: current state, prototype, production, and unsupported.
4. KiCad 10 IPC migration plan.
5. Prioritized work packages with acceptance criteria.
6. Recommended MVP and follow-on releases.
7. Technology choices and rejected alternatives.
8. Benchmark and evaluation plan.
9. Security, privacy, licensing, and compliance plan.
10. Training/evaluation plan for local AI.
11. Concrete 30-, 60-, and 90-day implementation targets.
12. Explicit risks and unknowns.

Do not claim the tool is completed merely because an MCP call, ERC, DRC, or simulation exits
successfully. The deliverable should identify missing engineering evidence and manual review
steps separately.
