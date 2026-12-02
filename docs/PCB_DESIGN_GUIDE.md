# Comprehensive PCB Design Guide: Multilayer, RF, Battery & KiCad

This guide serves as a complete reference for designing reliable, manufacturable, and compliant Printed Circuit Boards (PCBs), covering everything from multilayer stackups and RF signals to battery safety, regulatory standards, and KiCad-specific Design Rule Checks (DRC).

---

## 1. Pre-Layout & Schematic Best Practices

Before placing a single component on the PCB, a clean schematic prevents 80% of layout headaches.

* **Follow Reference Designs:** Always check the IC manufacturer's datasheet and evaluation board (EVB) layout guidelines, especially for RF transceivers, switching regulators, and battery chargers.
* **Decoupling Capacitors:** Place 100 nF ceramic capacitors as close as possible to every power pin of every IC, paired with bulk capacitance (10 uF to 47 uF) near power inputs.
* **Net Naming:** Use clear, consistent net names (e.g., `VCC_3V3`, `VBAT`, `SPI_MOSI`, `RF_ANT`). Never leave pins floating unless explicitly allowed by the datasheet; use "No Connect" (`X`) flags in KiCad for unused pins.
* **Test Points:** Add test points for power rails (`GND`, `3V3`, `VBAT`), programming headers (SWD/JTAG/UART), and critical signal lines for easier debugging.

---

## 2. Multilayer PCB Design & Stackups

Moving from a 2-layer to a 4-layer (or higher) board dramatically improves Signal Integrity (SI), Power Integrity (PI), and EMI/EMC performance.

### Recommended 4-Layer Stackup (Standard)
* **Layer 1 (Top):** Signals + Components (keep high-speed/RF traces here).
* **Layer 2 (Inner 1):** Solid, uninterrupted **Ground Plane (GND)**.
* **Layer 3 (Inner 2):** **Power Plane** (or mixed Power + low-speed signals, or a second GND plane for strict RF/EMC).
* **Layer 4 (Bottom):** Low-speed signals + secondary components.

### Key Multilayer Rules
* **Uninterrupted Return Paths:** High-speed signals return directly underneath their trace on the adjacent reference plane. **Never route a high-speed trace over a split in the ground plane.**
* **Via Stitching:** Place ground vias around the perimeter of the board (every lambda/20 to lambda/10 of the highest frequency, typically 2 mm to 5 mm apart) and near signal vias that change reference layers.
* **Power Plane Routing:** Keep power pours wide and avoid thin "necks" that restrict current flow.

---

## 3. RF & Radio Signal Design (Wi-Fi, BLE, LoRa, GPS)

Radio Frequency (RF) traces behave like transmission lines rather than simple wires. Poor layout causes signal loss, detuning, and failed regulatory tests.

### Controlled Impedance (50 Ohm)
* Most RF systems (antennas, transceivers, SMA/U.FL connectors) require a characteristic impedance of Z0 = 50 Ohm.
* Use a **Microstrip** (trace on Top layer over Layer 2 GND) or **Coplanar Waveguide with Ground (CPWG)** (trace on Top layer with GND pours on both sides stitched with vias, plus Layer 2 GND).
* Calculate exact trace width and spacing using your PCB manufacturer's specific dielectric constant (er, typically 4.2 to 4.6 for FR-4) and prepreg thickness.

### Antenna & RF Layout Rules
* **Keepout Zone:** Follow the antenna datasheet strictly. For PCB trace antennas or chip antennas, remove **all copper** (signal, power, and ground) on **all layers** beneath and around the antenna keepout area.
* **Pi-Matching Network:** Always include a 3-component Pi-network (series + two shunt pads, typically 0402 size) between the RF IC and the antenna to allow impedance tuning with a Vector Network Analyzer (VNA).
* **Short & Direct:** Keep RF traces as short as possible. Avoid 90-degree bends; use 45-degree miters or curved traces. Avoid placing vias in the RF signal path.
* **Via Fencing:** Surround RF traces and RF sections with a fence of grounded vias to isolate them from noisy digital circuits.
* **Crystal Oscillators:** Place crystals as close to the MCU/RF IC as possible. Keep traces short, symmetrical, and surrounded by a ground guard ring. Do not route other signals underneath the crystal.

---

## 4. Battery & Power Management Design

Designing with rechargeable batteries (Li-Ion, LiPo, LiFePO4) requires strict attention to safety, thermal management, and current handling.

### Battery Safety & Protection
* **Protection Circuit Module (PCM) / IC:** Never connect a raw Li-Ion/LiPo cell directly to a load without protection. Include over-charge, over-discharge, over-current, and short-circuit protection (e.g., DW01A + dual MOSFET, or integrated TI/ADI battery protectors).
* **Temperature Sensing (NTC):** Use a charger IC with an NTC thermistor input to halt charging if the battery is too cold (< 0 C) or too hot (> 45 C).
* **Reverse Polarity Protection:** Add a P-channel MOSFET or Schottky diode on the battery/power input to prevent catastrophic damage if the battery is connected backward.
* **Fusing:** Place a resettable PTC fuse or fast-blow fuse as close to the positive battery terminal (`VBAT+`) as possible.

### Power & Thermal Layout
* **Trace Width for Current:** Calculate trace widths using the **IPC-2221** standard based on maximum current, copper weight (1 oz ~ 35 um or 2 oz ~ 70 um), and allowable temperature rise (typically 10 C to 20 C).
* **Switching Regulators (Buck/Boost):** Minimize the area of the high-current switching loop (input capacitor -> switch -> inductor -> output capacitor -> ground). Place the inductor and input/output capacitors tightly next to the IC.
* **Thermal Vias:** For QFN/DFN power ICs with an exposed thermal pad, place an array of thermal vias (0.3 mm drill) connected to the internal/bottom ground plane to dissipate heat.
* **Creepage & Clearance:** Maintain adequate physical spacing between high-voltage or high-current battery terminals and low-voltage/ground traces to prevent arcing or dendrite growth.

---

## 5. Industry Standards, Rules & Regulations

If you plan to manufacture or sell your product commercially, you must design for compliance from day one.

### Manufacturing & Design Standards
* **IPC-2221:** Generic standard on printed board design (trace widths, clearances, spacing).
* **IPC-7351:** Standard for surface-mount (SMT) footprint land patterns.
* **IPC-A-610:** Acceptability of electronic assemblies (soldering quality, component alignment).
* **UL 94V-0:** Flammability rating for PCB laminate materials (standard for most FR-4 boards).
* **RoHS / REACH:** Restriction of Hazardous Substances (requires lead-free solder finishes like ENIG or Lead-Free HASL).

### Regulatory Compliance (RF & EMI/EMC)
* **FCC (USA) / CE (Europe) / WPC & BIS (India):** Required for any device containing a radio transmitter or high-speed digital clocks.
* **Pre-Certified Modules:** To save thousands of dollars on RF certification, use pre-certified modules (e.g., ESP32-WROOM, nRF52840 modules) rather than bare RF chips when possible.
* **ESD Protection:** Place TVS diodes as close as possible to all external connectors (USB, buttons, exposed pins, antenna ports) to pass IEC 61000-4-2 ESD testing.

---

## 6. KiCad-Specific Setup & Workflow

KiCad is a powerful EDA tool, but it requires proper configuration before routing.

### 1. Board Setup & Design Rules
Go to **File -> Board Setup**:
* **Board Stackup -> Physical Stackup:** Define your layer count (2, 4, 6), board thickness (usually 1.6 mm), and copper weights.
* **Design Rules -> Constraints:** Set these to match your PCB fab house (e.g., JLCPCB, PCBWay, Eurocircuits) capabilities, with a slight safety margin:
  * Minimum clearance: 0.15 mm (6 mil)
  * Minimum track width: 0.15 mm (6 mil)
  * Minimum via diameter: 0.45 mm / drill: 0.2 mm or 0.3 mm
  * Minimum annular ring: 0.13 mm
  * Copper to edge clearance: 0.3 mm to 0.5 mm

### 2. Net Classes
Go to **Board Setup -> Design Rules -> Net Classes**:
* **Default:** Standard signals (0.2 mm width, 0.2 mm clearance).
* **Power / Battery:** Wider traces (0.5 mm to 1.5 mm), larger vias (0.8 mm / 0.4 mm drill).
* **RF_50Ohm:** Exact calculated width (e.g., 0.32 mm on 4-layer) and specific clearance.
* **DiffPair (USB / Ethernet):** Set differential pair width and gap (e.g., 90 Ohm for USB).

### 3. Essential KiCad Tools
* **Interactive Router (`X`):** Use "Walk Around" or "Shove" mode for clean routing.
* **Copper Zones (`Ctrl + Shift + Z`):** Use zones for Ground and Power planes. Press **`B`** to refill all zones after moving traces or components.
* **Length Tuning:** Use `Route -> Tune Track Length` or `Tune Differential Pair Skew` for high-speed interfaces (USB, DDR, SDIO).
* **3D Viewer (`Alt + 3`):** Always inspect your board in 3D to catch mechanical collisions, overhanging connectors, and silkscreen readability issues.

---

## 7. Common KiCad ERC & DRC Violations (and How to Fix Them)

Before exporting Gerbers, run **ERC** (Electrical Rules Checker) in the Schematic Editor and **DRC** (Design Rules Checker) in the PCB Editor. Aim for **0 Errors**.

| Violation Type | Cause | How to Fix |
| :--- | :--- | :--- |
| **ERC: Pin not driven** | Power input pins (e.g., `VCC`, `GND`) aren't connected to a power output pin. | Place a `PWR_FLAG` symbol on your `VCC` and `GND` nets. |
| **ERC: Pin not connected** | An unused IC pin is left floating. | Attach a "No Connect" (`Q`) flag to the pin. |
| **DRC: Clearance Violation** | Two copper elements (traces, pads, zones) are closer than the minimum rule. | Move the trace, reduce trace width (if allowed), or press `B` to refill copper zones. |
| **DRC: Unconnected Items** | A net is not completely routed (ratsnest line still visible). | Route the missing connection or ensure a via actually connects to the intended plane. |
| **DRC: Courtyard Overlap** | Two component footprints are placed too close together. | Space components apart so their `F.Courtyard` / `B.Courtyard` outlines do not touch. |
| **DRC: Silkscreen Clipped by Solder Mask** | Component text or outline overlaps a copper pad. | Move the reference designator (`R1`, `C2`) away from pads so ink isn't printed on solderable areas. |
| **DRC: Copper Too Close to Board Edge** | A trace or zone pour is too close to the `Edge.Cuts` outline. | Pull traces back by at least 0.3 mm-0.5 mm to prevent damage during V-scoring/routing. |
| **DRC: Thermal Relief / Starved Thermal** | A pad connected to a zone has too few spokes connecting it. | Adjust zone clearance/spoke width, or move nearby vias that are blocking the copper pour. |
| **DRC: Annular Ring Too Small** | The copper ring around a drilled hole is thinner than the fab's minimum. | Increase the via/pad outer diameter or decrease the drill hole size. |

---

## 8. Pre-Fabrication Checklist

Before sending your files to the manufacturer:
1. **Run DRC:** Confirm zero errors and review all warnings.
2. **Refill Zones:** Press `B` one final time.
3. **Verify Board Outline:** Ensure `Edge.Cuts` is a single, completely closed loop with no overlapping lines.
4. **Check Polarity & Pin 1:** Verify diodes, LEDs, electrolytic capacitors, battery connectors, and ICs have clear Pin 1 / `+` / `-` markings on the silkscreen.
5. **Generate Fabrication Outputs:**
   * **Gerber Files:** `F.Cu`, `B.Cu`, `In1.Cu`, `In2.Cu` (if 4-layer), `F.Paste`, `B.Paste`, `F.Silkscreen`, `B.Silkscreen`, `F.Mask`, `B.Mask`, `Edge.Cuts`.
   * **Drill Files:** Generate Excellon `.drl` files (PTH and NPTH).
   * **Assembly Files (if using PCBA):** Export BOM (`.csv`) and Component Placement / Pick-and-Place (`.pos` / `.csv`).
6. **Inspect Gerbers:** Open the exported files in KiCad's **Gerber Viewer** (or an online viewer) to visually verify every layer before ordering.
