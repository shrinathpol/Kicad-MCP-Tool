from __future__ import annotations

import json
import os
import time
from collections import Counter
from pathlib import Path

os.environ["KICAD_MCP_WORKSPACE"] = r"E:\Program\Kicad-MCP-Tool-main\projects"

from kicad_mcp import server  # noqa: E402

PROJECT = "ble_speaker_20w"
PROJECT_DIR = Path(os.environ["KICAD_MCP_WORKSPACE"]) / PROJECT
ACTIVITY_LOG = PROJECT_DIR / ".kicad_mcp_activity.jsonl"


def log_event(step: str, detail: str) -> None:
    entry = {"ts": time.time(), "step": step, "detail": detail}
    with ACTIVITY_LOG.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(entry) + "\n")
    print(f"[{step}] {detail}", flush=True)


def build_schematic() -> dict[str, object]:
    ACTIVITY_LOG.write_text("", encoding="utf-8")
    bom_path = PROJECT_DIR / "bom.csv"
    if bom_path.exists():
        bom_path.unlink()

    log_event(
        "init",
        "Creating Premium Portable 20W+20W Stereo BLE Speaker on A3 (135x85 mm PCB)",
    )
    server.create_project(
        PROJECT,
        width_mm=135.0,
        height_mm=85.0,
        overwrite=True,
        copper_layers=2,
        paper_size="A3",
    )
    server.set_board_constraints(
        PROJECT,
        min_clearance_mm=0.2,
        min_track_width_mm=0.25,
        min_via_diameter_mm=0.6,
        min_via_drill_mm=0.2,
        min_copper_edge_clearance_mm=0.5,
    )

    # Spacious A3 schematic layout (x: 30..385, y: 20..255) — proper symbol rotations, zero overlap
    # Tuple: (lib_id, ref, val, x_mm, y_mm, footprint, rotation_deg)
    components = [
        # --- TOP-LEFT: Portable 4S Battery + DC Charger Input + Power Switch + ORing + Fuse (+BATT) ---
        ("Connector:Screw_Terminal_01x02", "J7", "BAT_4S_14.8V", 34, 46, "TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-2_1x02_P5.00mm_Horizontal", 180.0),
        ("Switch:SW_SPDT", "SW5", "PWR_SW", 66, 46, "Button_Switch_THT:SW_Slide_SPDT_Straight_CK_OS102011MS2Q", 0.0),
        ("Device:D_Schottky", "D4", "SS34", 84, 44, "Diode_SMD:D_SMB", 180.0),
        ("Connector:Barrel_Jack", "J1", "16.8V_CHG_IN", 34, 72, "Connector_BarrelJack:BarrelJack_Horizontal", 0.0),
        ("Device:D_Schottky", "D3", "SS34", 72, 70, "Diode_SMD:D_SMB", 180.0),
        ("Device:Fuse", "F1", "3A", 102, 56, "Fuse:Fuse_1812_4532Metric", 270.0),
        ("Device:C_Polarized", "C1", "470uF/35V", 120, 56, "Capacitor_THT:CP_Radial_D10.0mm_P5.00mm", 0.0),
        # Battery Voltage Monitor Divider (VBAT_SENSE -> ESP32 IO36)
        ("Device:R", "R20", "100k", 84, 92, "Resistor_SMD:R_0603_1608Metric", 0.0),
        ("Device:R", "R21", "22k", 102, 92, "Resistor_SMD:R_0603_1608Metric", 0.0),
        ("Device:C", "C22", "100nF", 120, 92, "Capacitor_SMD:C_0603_1608Metric", 0.0),

        # --- MID-LEFT: +5V Buck Regulator & +3.3V Low-Noise LDO ---
        ("Regulator_Switching:LM2596S-5", "U1", "LM2596S-5", 46, 138, "Package_TO_SOT_SMD:TO-263-5_TabPin3", 0.0),
        ("Device:D_Schottky", "D1", "SS34", 74, 152, "Diode_SMD:D_SMB", 90.0),
        ("Device:L", "L1", "33uH", 92, 136, "Inductor_SMD:L_12x12mm_H8mm", 270.0),
        ("Device:C_Polarized", "C2", "220uF/10V", 114, 144, "Capacitor_THT:CP_Radial_D8.0mm_P3.50mm", 0.0),
        ("Device:C", "C10", "10uF", 40, 184, "Capacitor_SMD:C_1206_3216Metric", 0.0),
        ("Regulator_Linear:AMS1117-3.3", "U5", "AMS1117-3.3", 64, 184, "Package_TO_SOT_SMD:SOT-223-3_TabPin2", 0.0),
        ("Device:C", "C11", "22uF", 88, 184, "Capacitor_SMD:C_1206_3216Metric", 0.0),

        # --- BOTTOM-LEFT: USB-C + ESD Protection + CH340C USB-UART + BOOT Button ---
        ("Connector:USB_C_Receptacle_USB2.0_16P", "J8", "USB_C_CHG_PROG", 42, 228, "Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12", 0.0),
        ("Power_Protection:USBLC6-2SC6", "D6", "USBLC6-2SC6", 100, 224, "Package_TO_SOT_SMD:SOT-23-6", 0.0),
        ("Device:R", "R22", "5.1k", 68, 246, "Resistor_SMD:R_0603_1608Metric", 0.0),
        ("Device:R", "R23", "5.1k", 78, 246, "Resistor_SMD:R_0603_1608Metric", 0.0),
        ("Device:D_Schottky", "D5", "SS14", 118, 206, "Diode_SMD:D_SMA", 180.0),
        ("Interface_USB:CH340C", "U6", "CH340C", 136, 228, "Package_SO:SOIC-16_3.9x9.9mm_P1.27mm", 0.0),
        ("Device:C", "C23", "100nF", 170, 236, "Capacitor_SMD:C_0603_1608Metric", 0.0),
        ("Switch:SW_Push", "SW6", "BOOT_FLASH", 164, 200, "Button_Switch_SMD:SW_SPST_TL3342", 0.0),

        # --- TOP-CENTER: BLE MCU (ESP32-WROOM-32) + Reset + Status LED ---
        ("RF_Module:ESP32-WROOM-32", "U2", "ESP32-WROOM-32", 210, 72, "RF_Module:ESP32-WROOM-32", 0.0),
        ("Device:R", "R1", "10k", 164, 54, "Resistor_SMD:R_0603_1608Metric", 0.0),
        ("Device:C", "C3", "100nF", 178, 38, "Capacitor_SMD:C_0603_1608Metric", 0.0),
        ("Device:C", "C4", "100nF", 164, 74, "Capacitor_SMD:C_0603_1608Metric", 0.0),
        ("Device:R", "R2", "1k", 248, 46, "Resistor_SMD:R_0603_1608Metric", 90.0),
        ("Device:LED", "D2", "BLE_STAT", 266, 46, "LED_SMD:LED_0805_2012Metric", 180.0),

        # --- MID-CENTER: Hi-Fi 32-bit I2S Stereo DAC (PCM5102A) + UART & 3.5mm AUX ---
        ("Audio:PCM5102A", "U7", "PCM5102A", 224, 154, "Package_SO:TSSOP-20_4.4x6.5mm_P0.65mm", 0.0),
        ("Device:C", "C24", "100nF", 180, 134, "Capacitor_SMD:C_0603_1608Metric", 0.0),
        ("Device:C", "C25", "2.2uF", 180, 154, "Capacitor_SMD:C_0603_1608Metric", 0.0),
        ("Device:C", "C26", "2.2uF", 180, 174, "Capacitor_SMD:C_0603_1608Metric", 0.0),
        ("Device:C", "C27", "100nF", 262, 154, "Capacitor_SMD:C_0603_1608Metric", 0.0),
        ("Connector_Generic:Conn_01x04", "J4", "UART_PROG", 142, 144, "Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical", 0.0),
        ("Connector_Audio:AudioJack3", "J6", "AUX_3.5MM", 154, 176, "Connector_Audio:Jack_3.5mm_CUI_SJ-3523-SMT_Horizontal", 0.0),

        # --- BOTTOM-CENTER: Music-Synced RGB LED Array (4x WS2812B) + User Control Buttons ---
        ("Device:R", "R11", "330R", 182, 214, "Resistor_SMD:R_0603_1608Metric", 90.0),
        ("LED:WS2812B", "LED1", "WS2812B", 200, 214, "LED_SMD:LED_WS2812B-Mini_PLCC4_3.5x3.5mm", 0.0),
        ("LED:WS2812B", "LED2", "WS2812B", 218, 214, "LED_SMD:LED_WS2812B-Mini_PLCC4_3.5x3.5mm", 0.0),
        ("LED:WS2812B", "LED3", "WS2812B", 236, 214, "LED_SMD:LED_WS2812B-Mini_PLCC4_3.5x3.5mm", 0.0),
        ("LED:WS2812B", "LED4", "WS2812B", 254, 214, "LED_SMD:LED_WS2812B-Mini_PLCC4_3.5x3.5mm", 0.0),
        ("Connector_Generic:Conn_01x03", "J5", "RGB_EXT", 274, 214, "Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical", 0.0),
        ("Device:C", "C20", "100nF", 208, 234, "Capacitor_SMD:C_0603_1608Metric", 0.0),
        ("Device:C", "C21", "100nF", 244, 234, "Capacitor_SMD:C_0603_1608Metric", 0.0),
        ("Switch:SW_Push", "SW1", "PLAY_PAIR", 190, 254, "Button_Switch_SMD:SW_SPST_TL3342", 0.0),
        ("Switch:SW_Push", "SW2", "VOL_UP", 210, 254, "Button_Switch_SMD:SW_SPST_TL3342", 0.0),
        ("Switch:SW_Push", "SW3", "VOL_DN", 230, 254, "Button_Switch_SMD:SW_SPST_TL3342", 0.0),
        ("Switch:SW_Push", "SW4", "RGB_MODE", 250, 254, "Button_Switch_SMD:SW_SPST_TL3342", 0.0),

        # --- TOP-RIGHT: Left 20W Audio Power Amplifier (TDA2050 + Zobel Network) ---
        ("Amplifier_Audio:TDA2050", "U3", "TDA2050_L", 342, 62, "Package_TO_SOT_THT:TO-220-5_P3.4x3.7mm_StaggerOdd_Lead3.8mm_Vertical", 0.0),
        ("Device:C", "C6", "1uF", 296, 54, "Capacitor_SMD:C_0805_2012Metric", 90.0),
        ("Device:R", "R3", "22k", 316, 42, "Resistor_SMD:R_0603_1608Metric", 0.0),
        ("Device:R", "R4", "22k", 316, 70, "Resistor_SMD:R_0603_1608Metric", 0.0),
        ("Device:R", "R5", "22k", 342, 92, "Resistor_SMD:R_0603_1608Metric", 270.0),
        ("Device:R", "R6", "1k", 322, 92, "Resistor_SMD:R_0603_1608Metric", 0.0),
        ("Device:C", "C7", "22uF", 304, 92, "Capacitor_SMD:C_1206_3216Metric", 0.0),
        ("Device:C", "C5", "10uF", 358, 36, "Capacitor_SMD:C_1206_3216Metric", 0.0),
        ("Device:C", "C9", "100nF", 374, 36, "Capacitor_SMD:C_0805_2012Metric", 0.0),
        ("Device:R", "R24", "2.2R", 362, 92, "Resistor_SMD:R_1206_3216Metric", 0.0),
        ("Device:C", "C28", "100nF", 380, 92, "Capacitor_SMD:C_0805_2012Metric", 0.0),
        ("Device:C_Polarized", "C8", "1000uF/25V", 364, 64, "Capacitor_THT:CP_Radial_D12.5mm_P5.00mm", 270.0),
        ("Connector:Screw_Terminal_01x02", "J2", "SPK_L_20W", 384, 64, "TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-2_1x02_P5.00mm_Horizontal", 0.0),

        # --- BOTTOM-RIGHT: Right 20W Audio Power Amplifier (TDA2050 + Zobel Network) ---
        ("Amplifier_Audio:TDA2050", "U4", "TDA2050_R", 342, 168, "Package_TO_SOT_THT:TO-220-5_P3.4x3.7mm_StaggerOdd_Lead3.8mm_Vertical", 0.0),
        ("Device:C", "C16", "1uF", 296, 160, "Capacitor_SMD:C_0805_2012Metric", 90.0),
        ("Device:R", "R13", "22k", 316, 148, "Resistor_SMD:R_0603_1608Metric", 0.0),
        ("Device:R", "R14", "22k", 316, 176, "Resistor_SMD:R_0603_1608Metric", 0.0),
        ("Device:R", "R15", "22k", 342, 198, "Resistor_SMD:R_0603_1608Metric", 270.0),
        ("Device:R", "R16", "1k", 322, 198, "Resistor_SMD:R_0603_1608Metric", 0.0),
        ("Device:C", "C17", "22uF", 304, 198, "Capacitor_SMD:C_1206_3216Metric", 0.0),
        ("Device:C", "C15", "10uF", 358, 142, "Capacitor_SMD:C_1206_3216Metric", 0.0),
        ("Device:C", "C19", "100nF", 374, 142, "Capacitor_SMD:C_0805_2012Metric", 0.0),
        ("Device:R", "R25", "2.2R", 362, 198, "Resistor_SMD:R_1206_3216Metric", 0.0),
        ("Device:C", "C29", "100nF", 380, 198, "Capacitor_SMD:C_0805_2012Metric", 0.0),
        ("Device:C_Polarized", "C18", "1000uF/25V", 364, 170, "Capacitor_THT:CP_Radial_D12.5mm_P5.00mm", 270.0),
        ("Connector:Screw_Terminal_01x02", "J3", "SPK_R_20W", 384, 170, "TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-2_1x02_P5.00mm_Horizontal", 0.0),

        # --- MECHANICAL: 4x M3 Corner Mounting Holes ---
        ("Mechanical:MountingHole", "H1", "M3_MOUNT", 304, 248, "MountingHole:MountingHole_3.2mm_M3", 0.0),
        ("Mechanical:MountingHole", "H2", "M3_MOUNT", 322, 248, "MountingHole:MountingHole_3.2mm_M3", 0.0),
        ("Mechanical:MountingHole", "H3", "M3_MOUNT", 340, 248, "MountingHole:MountingHole_3.2mm_M3", 0.0),
        ("Mechanical:MountingHole", "H4", "M3_MOUNT", 358, 248, "MountingHole:MountingHole_3.2mm_M3", 0.0),

        # --- STANDALONE POWER FLAG LEGEND (top-left, clear of all components) ---
        ("power:+BATT", "#PWR90", "+BATT", 34, 22, "", 0.0),
        ("power:GND", "#PWR91", "GND", 64, 22, "", 0.0),
        ("power:+5V", "#PWR92", "+5V", 94, 22, "", 0.0),
        ("power:VBUS", "#PWR93", "VBUS", 124, 22, "", 0.0),
    ]
    for lib_id, ref, val, x_mm, y_mm, fp, rot in components:
        server.add_component(PROJECT, lib_id, ref, val, x_mm, y_mm, fp, rot)
        log_event("add_component", f"{ref} ({val}) [{fp or 'power'}]")

    # Standardized 90-degree orthogonal wires (default width = 0, never crossing symbol bodies)
    wires = [
        # Standalone PWR_FLAG pairs are wired below via attach_power_symbol(offset_x_mm=7.62)
        # Battery + power switch + ORing + fuse + bulk cap
        ("J7", "1", "SW5", "2"),
        ("SW5", "1", "D4", "2"),
        ("D4", "1", "F1", "1"),
        ("J1", "1", "D3", "2"),
        ("D3", "1", "F1", "1"),
        ("F1", "2", "C1", "1"),
        # Battery voltage sense divider
        ("R20", "2", "R21", "1"),
        ("R21", "1", "C22", "1"),
        # +5V buck stage (U1.OUT -> L1.1; D1 catch diode cathode -> L1.1; L1.2 -> C2.1)
        ("U1", "2", "L1", "1"),
        ("D1", "1", "L1", "1"),
        ("L1", "2", "C2", "1"),
        # +3.3V LDO
        ("C10", "1", "U5", "3"),
        ("U5", "2", "C11", "1"),
        # USB-C CC pull-downs + CH340C V3 cap
        ("J8", "A5", "R22", "1"),
        ("J8", "B5", "R23", "1"),
        ("U6", "4", "C23", "1"),
        # PCM5102A adjacent +3V3 and GND pin ties (shared single power symbols)
        ("U7", "1", "U7", "20"),
        ("U7", "20", "U7", "8"),
        ("U7", "3", "U7", "19"),
        ("U7", "19", "U7", "9"),
        ("U7", "12", "U7", "11"),
        ("U7", "11", "U7", "10"),
        # ESP32 local circuits (R2 horizontal, D2 anode left)
        ("R1", "2", "C4", "1"),
        ("C4", "1", "U2", "3"),
        ("U2", "24", "R2", "2"),
        ("R2", "1", "D2", "2"),
        # Music-synced RGB LED daisy chain (R11 horizontal: pin 2 left, pin 1 right)
        ("R11", "1", "LED1", "4"),
        ("LED1", "2", "LED2", "4"),
        ("LED2", "2", "LED3", "4"),
        ("LED3", "2", "LED4", "4"),
        ("LED4", "2", "J5", "2"),
        # Left 20W amp + Zobel network (C6 horizontal: pin 1 right, pin 2 left -> orient/wire cleanly)
        ("C6", "1", "U3", "1"),
        ("R3", "2", "R4", "1"),
        ("R3", "2", "C6", "1"),
        ("U3", "2", "R5", "1"),
        ("R5", "1", "R6", "1"),
        ("R6", "2", "C7", "1"),
        ("U3", "4", "R5", "2"),
        ("U3", "4", "C8", "1"),
        ("C8", "2", "J2", "1"),
        ("U3", "4", "R24", "1"),
        ("R24", "2", "C28", "1"),
        # Right 20W amp + Zobel network
        ("C16", "1", "U4", "1"),
        ("R13", "2", "R14", "1"),
        ("R13", "2", "C16", "1"),
        ("U4", "2", "R15", "1"),
        ("R15", "1", "R16", "1"),
        ("R16", "2", "C17", "1"),
        ("U4", "4", "R15", "2"),
        ("U4", "4", "C18", "1"),
        ("C18", "2", "J3", "1"),
        ("U4", "4", "R25", "1"),
        ("R25", "2", "C29", "1"),
    ]
    for ref_a, pin_a, ref_b, pin_b in wires:
        server.connect_component_pins(PROJECT, ref_a, pin_a, ref_b, pin_b)
    log_event(
        "connect_pins",
        f"Added {len(wires)} standardized 90-degree orthogonal wires (default width)",
    )

    # Real KiCad Power Symbols with clean wire-stub offsets (never stacked on component text)
    power_attachments = [
        # Standalone PWR_FLAG pairs in top-left legend
        ("#PWR90", "1", "power:PWR_FLAG", 7.62, 0.0),
        ("#PWR91", "1", "power:PWR_FLAG", 7.62, 0.0),
        ("#PWR92", "1", "power:PWR_FLAG", 7.62, 0.0),
        ("#PWR93", "1", "power:PWR_FLAG", 7.62, 0.0),
        # GND symbols (clean downward or outward stub)
        ("J7", "2", "power:GND", 2.54, 2.54),
        ("J1", "2", "power:GND", 0.0, 2.54),
        ("C1", "2", "power:GND", 0.0, 2.54),
        ("R21", "2", "power:GND", 0.0, 2.54),
        ("C22", "2", "power:GND", 0.0, 2.54),
        ("U1", "3", "power:GND", 0.0, 2.54),
        ("U1", "5", "power:GND", -2.54, 2.54),
        ("D1", "2", "power:GND", 0.0, 2.54),
        ("C2", "2", "power:GND", 0.0, 2.54),
        ("C10", "2", "power:GND", 0.0, 2.54),
        ("U5", "1", "power:GND", 0.0, 2.54),
        ("C11", "2", "power:GND", 0.0, 2.54),
        ("J8", "A1", "power:GND", 0.0, 5.08),
        ("J8", "SH", "power:GND", -5.08, 5.08),
        ("D6", "2", "power:GND", 0.0, 2.54),
        ("R22", "2", "power:GND", 0.0, 2.54),
        ("R23", "2", "power:GND", 0.0, 2.54),
        ("U6", "1", "power:GND", 0.0, 2.54),
        ("C23", "2", "power:GND", 0.0, 2.54),
        ("SW6", "2", "power:GND", 0.0, 2.54),
        ("U2", "1", "power:GND", 0.0, 5.08),
        ("C4", "2", "power:GND", 0.0, 2.54),
        ("C3", "2", "power:GND", 0.0, 2.54),
        ("D2", "1", "power:GND", 2.54, 2.54),
        ("U7", "19", "power:GND", 0.0, 5.08),
        ("U7", "10", "power:GND", -15.24, 2.54),
        ("U7", "16", "power:GND", -5.08, 7.62),
        ("C24", "2", "power:GND", 0.0, 2.54),
        ("C26", "2", "power:GND", 0.0, 2.54),
        ("C27", "2", "power:GND", 0.0, 2.54),
        ("LED1", "3", "power:GND", 0.0, 2.54),
        ("LED2", "3", "power:GND", 0.0, 2.54),
        ("LED3", "3", "power:GND", 0.0, 2.54),
        ("LED4", "3", "power:GND", 0.0, 2.54),
        ("J5", "3", "power:GND", -2.54, 2.54),
        ("C20", "2", "power:GND", 0.0, 2.54),
        ("C21", "2", "power:GND", 0.0, 2.54),
        ("SW1", "2", "power:GND", 0.0, 2.54),
        ("SW2", "2", "power:GND", 0.0, 2.54),
        ("SW3", "2", "power:GND", 0.0, 2.54),
        ("SW4", "2", "power:GND", 0.0, 2.54),
        ("J4", "4", "power:GND", -2.54, 2.54),
        ("J6", "S", "power:GND", -2.54, 2.54),
        ("U3", "3", "power:GND", 0.0, 2.54),
        ("R4", "2", "power:GND", 0.0, 2.54),
        ("C7", "2", "power:GND", 0.0, 2.54),
        ("C5", "2", "power:GND", 0.0, 2.54),
        ("C9", "2", "power:GND", 0.0, 2.54),
        ("C28", "2", "power:GND", 0.0, 2.54),
        ("J2", "2", "power:GND", -2.54, 2.54),
        ("U4", "3", "power:GND", 0.0, 2.54),
        ("R14", "2", "power:GND", 0.0, 2.54),
        ("C17", "2", "power:GND", 0.0, 2.54),
        ("C15", "2", "power:GND", 0.0, 2.54),
        ("C19", "2", "power:GND", 0.0, 2.54),
        ("C29", "2", "power:GND", 0.0, 2.54),
        ("J3", "2", "power:GND", -2.54, 2.54),
        # +BATT rail symbols (clean upward stubs)
        ("C1", "1", "power:+BATT", 0.0, -2.54),
        ("R20", "1", "power:+BATT", 0.0, -2.54),
        ("U1", "1", "power:+BATT", -2.54, -2.54),
        ("U3", "5", "power:+BATT", 0.0, -2.54),
        ("R3", "1", "power:+BATT", 0.0, -2.54),
        ("C5", "1", "power:+BATT", 0.0, -2.54),
        ("C9", "1", "power:+BATT", 0.0, -2.54),
        ("U4", "5", "power:+BATT", 0.0, -2.54),
        ("R13", "1", "power:+BATT", 0.0, -2.54),
        ("C15", "1", "power:+BATT", 0.0, -2.54),
        ("C19", "1", "power:+BATT", 0.0, -2.54),
        # +5V rail symbols (clean upward/side stubs)
        ("U1", "4", "power:+5V", 2.54, -2.54),
        ("L1", "2", "power:+5V", 2.54, -2.54),
        ("C10", "1", "power:+5V", 0.0, -2.54),
        ("D5", "1", "power:+5V", 2.54, -2.54),
        ("U6", "16", "power:+5V", 0.0, -2.54),
        ("LED1", "1", "power:+5V", 0.0, -2.54),
        ("LED2", "1", "power:+5V", 0.0, -2.54),
        ("LED3", "1", "power:+5V", 0.0, -2.54),
        ("LED4", "1", "power:+5V", 0.0, -2.54),
        ("J5", "1", "power:+5V", -2.54, -2.54),
        ("C20", "1", "power:+5V", 0.0, -2.54),
        ("C21", "1", "power:+5V", 0.0, -2.54),
        # +3V3 rail symbols
        ("C11", "1", "power:+3V3", 0.0, -2.54),
        ("U2", "2", "power:+3V3", -2.54, -2.54),
        ("R1", "1", "power:+3V3", 0.0, -2.54),
        ("C3", "1", "power:+3V3", 0.0, -2.54),
        ("J4", "1", "power:+3V3", -2.54, -2.54),
        ("U7", "20", "power:+3V3", 0.0, -5.08),
        ("C24", "1", "power:+3V3", 0.0, -2.54),
        # USB VBUS symbols
        ("J8", "A4", "power:VBUS", 5.08, -5.08),
        ("D6", "5", "power:VBUS", 0.0, -2.54),
        ("D5", "2", "power:VBUS", -2.54, -2.54),
    ]
    for ref, pin, sym, ox, oy in power_attachments:
        server.attach_power_symbol(PROJECT, ref, pin, sym, ox, oy)
    log_event(
        "power_symbols",
        f"Attached {len(power_attachments)} real KiCad power symbols with clean stubs",
    )

    # Neat signal-bus net labels (signals only; zero power/ground text labels)
    signal_labels = [
        ("R20", "2", "VBAT_SENSE"),
        ("U2", "4", "VBAT_SENSE"),
        ("J8", "A6", "USB_DP"),
        ("J8", "B6", "USB_DP"),
        ("D6", "1", "USB_DP"),
        ("D6", "6", "USB_DP"),
        ("U6", "5", "USB_DP"),
        ("J8", "A7", "USB_DM"),
        ("J8", "B7", "USB_DM"),
        ("D6", "3", "USB_DM"),
        ("D6", "4", "USB_DM"),
        ("U6", "6", "USB_DM"),
        ("U6", "2", "UART_RX"),
        ("U6", "3", "UART_TX"),
        ("U2", "34", "UART_RX"),
        ("U2", "35", "UART_TX"),
        ("J4", "2", "UART_TX"),
        ("J4", "3", "UART_RX"),
        ("SW6", "1", "ESP_BOOT"),
        ("U2", "25", "ESP_BOOT"),
        # I2S Stereo DAC + PCM5102A passives
        ("U2", "11", "I2S_BCK"),
        ("U2", "10", "I2S_DIN"),
        ("U2", "36", "I2S_LRCK"),
        ("U2", "33", "DAC_XSMT"),
        ("U7", "13", "I2S_BCK"),
        ("U7", "14", "I2S_DIN"),
        ("U7", "15", "I2S_LRCK"),
        ("U7", "17", "DAC_XSMT"),
        ("U7", "2", "DAC_CAPP"),
        ("C25", "1", "DAC_CAPP"),
        ("U7", "4", "DAC_CAPM"),
        ("C25", "2", "DAC_CAPM"),
        ("U7", "5", "DAC_VNEG"),
        ("C26", "1", "DAC_VNEG"),
        ("U7", "18", "DAC_LDOO"),
        ("C27", "1", "DAC_LDOO"),
        ("U7", "6", "AUDIO_L"),
        ("U7", "7", "AUDIO_R"),
        ("C6", "2", "AUDIO_L"),
        ("C16", "2", "AUDIO_R"),
        # AUX, Controls, RGB
        ("U2", "6", "AUX_L"),
        ("U2", "7", "AUX_R"),
        ("J6", "T", "AUX_L"),
        ("J6", "R", "AUX_R"),
        ("U2", "8", "BTN_RGB"),
        ("U2", "12", "BTN_VOL_DN"),
        ("U2", "13", "BTN_VOL_UP"),
        ("U2", "16", "BTN_PLAY"),
        ("SW1", "1", "BTN_PLAY"),
        ("SW2", "1", "BTN_VOL_UP"),
        ("SW3", "1", "BTN_VOL_DN"),
        ("SW4", "1", "BTN_RGB"),
        ("U2", "30", "RGB_DATA"),
        ("R11", "2", "RGB_DATA"),
    ]
    for ref, pin, net in signal_labels:
        server.label_component_pin(PROJECT, ref, pin, net)
    log_event("net_labels", f"Applied {len(signal_labels)} signal-bus net labels")

    # Unused pins marked explicitly no-connect
    server.mark_pin_no_connect(PROJECT, "SW5", "3")
    for pin in ("A8", "B8"):
        server.mark_pin_no_connect(PROJECT, "J8", pin)
    for pin in ("9", "10", "11", "12", "13", "14", "15"):
        server.mark_pin_no_connect(PROJECT, "U6", pin)

    unused_u2_pins = [
        "5", "9", "14",
        "17", "18", "19", "20", "21", "22", "23",
        "26", "27", "28", "29", "31", "37",
    ]
    for pin in unused_u2_pins:
        server.mark_pin_no_connect(PROJECT, "U2", pin)
    log_event(
        "no_connect",
        f"Marked {len(unused_u2_pins) + 10} unused pins as no-connect",
    )

    bom = server.export_bom(PROJECT)
    log_event("export_bom", f"Exported BOM ({bom['component_count']} physical components)")

    erc = server.run_erc(PROJECT)
    log_event("run_erc", f"ERC success={erc['success']} exit_code={erc['exit_code']}")
    return erc


def place_pcb() -> dict[str, object]:
    # 135x85 mm board outline is x: 100..235, y: 100..185
    # Footprints match schematic 1:1 (0603 signals, 0805 coupling/snubbers, 1206 bulk/Zobel, SMB 3A diodes, 1812 fuse)
    placements = [
        # 4x M3 Corner Mounting Holes
        ("MountingHole:MountingHole_3.2mm_M3", "H1", 105.0, 105.0, 0.0),
        ("MountingHole:MountingHole_3.2mm_M3", "H2", 230.0, 105.0, 0.0),
        ("MountingHole:MountingHole_3.2mm_M3", "H3", 105.0, 180.0, 0.0),
        ("MountingHole:MountingHole_3.2mm_M3", "H4", 230.0, 180.0, 0.0),
        # Left edge: USB-C + ESD + CH340C, Barrel Jack, 4S Battery, Power Switch
        ("Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12", "J8", 109.0, 117.0, 90.0),
        ("Package_TO_SOT_SMD:SOT-23-6", "D6", 119.5, 113.5, 0.0),
        ("Resistor_SMD:R_0603_1608Metric", "R22", 114.0, 106.0, 0.0),
        ("Resistor_SMD:R_0603_1608Metric", "R23", 114.0, 110.0, 0.0),
        ("Diode_SMD:D_SMA", "D5", 118.5, 121.0, 0.0),
        ("Package_SO:SOIC-16_3.9x9.9mm_P1.27mm", "U6", 115.0, 132.0, 0.0),
        ("Capacitor_SMD:C_0603_1608Metric", "C23", 122.0, 129.0, 0.0),
        ("Button_Switch_SMD:SW_SPST_TL3342", "SW6", 124.0, 138.0, 0.0),
        ("Connector_BarrelJack:BarrelJack_Horizontal", "J1", 115.0, 150.0, 0.0),
        ("TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-2_1x02_P5.00mm_Horizontal", "J7", 110.0, 166.0, 90.0),
        ("Button_Switch_THT:SW_Slide_SPDT_Straight_CK_OS102011MS2Q", "SW5", 124.0, 160.0, 0.0),
        ("Diode_SMD:D_SMB", "D3", 130.0, 150.0, 0.0),
        ("Diode_SMD:D_SMB", "D4", 137.0, 160.0, 0.0),
        ("Fuse:Fuse_1812_4532Metric", "F1", 139.0, 150.0, 0.0),
        ("Capacitor_THT:CP_Radial_D10.0mm_P5.00mm", "C1", 147.0, 161.0, 0.0),
        ("Resistor_SMD:R_0603_1608Metric", "R20", 138.0, 139.5, 0.0),
        ("Resistor_SMD:R_0603_1608Metric", "R21", 138.0, 144.0, 0.0),
        ("Capacitor_SMD:C_0603_1608Metric", "C22", 144.0, 139.5, 0.0),
        # +5V Buck & +3.3V LDO
        ("Package_TO_SOT_SMD:TO-263-5_TabPin3", "U1", 156.0, 146.0, 0.0),
        ("Diode_SMD:D_SMB", "D1", 163.0, 163.0, 0.0),
        ("Inductor_SMD:L_12x12mm_H8mm", "L1", 174.0, 148.0, 0.0),
        ("Capacitor_THT:CP_Radial_D8.0mm_P3.50mm", "C2", 189.0, 150.0, 0.0),
        ("Capacitor_SMD:C_1206_3216Metric", "C10", 131.0, 143.0, 0.0),
        ("Package_TO_SOT_SMD:SOT-223-3_TabPin2", "U5", 133.5, 133.5, 0.0),
        ("Capacitor_SMD:C_1206_3216Metric", "C11", 143.0, 133.5, 0.0),
        # ESP32 BLE MCU + support passives + UART + 3.5mm AUX
        ("RF_Module:ESP32-WROOM-32", "U2", 142.0, 117.0, 0.0),
        ("Resistor_SMD:R_0603_1608Metric", "R1", 162.0, 111.0, 0.0),
        ("Capacitor_SMD:C_0603_1608Metric", "C3", 157.0, 116.0, 0.0),
        ("Capacitor_SMD:C_0603_1608Metric", "C4", 157.0, 121.0, 0.0),
        ("Resistor_SMD:R_0603_1608Metric", "R2", 157.0, 126.0, 0.0),
        ("LED_SMD:LED_0805_2012Metric", "D2", 163.0, 126.0, 0.0),
        ("Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical", "J4", 106.0, 134.0, 0.0),
        ("Connector_Audio:Jack_3.5mm_CUI_SJ-3523-SMT_Horizontal", "J6", 122.0, 177.0, 270.0),
        # Hi-Fi I2S Stereo DAC (PCM5102A) + passives
        ("Package_SO:TSSOP-20_4.4x6.5mm_P0.65mm", "U7", 174.0, 132.0, 0.0),
        ("Capacitor_SMD:C_0603_1608Metric", "C24", 166.0, 131.0, 0.0),
        ("Capacitor_SMD:C_0603_1608Metric", "C25", 166.0, 136.0, 0.0),
        ("Capacitor_SMD:C_0603_1608Metric", "C26", 182.0, 131.0, 0.0),
        ("Capacitor_SMD:C_0603_1608Metric", "C27", 182.0, 136.0, 0.0),
        # Music-Synced RGB LED Strip + User Buttons (front edge y=174..179)
        ("Resistor_SMD:R_0603_1608Metric", "R11", 134.0, 177.0, 0.0),
        ("LED_SMD:LED_WS2812B-Mini_PLCC4_3.5x3.5mm", "LED1", 142.0, 177.0, 0.0),
        ("Capacitor_SMD:C_0603_1608Metric", "C20", 149.0, 177.0, 0.0),
        ("LED_SMD:LED_WS2812B-Mini_PLCC4_3.5x3.5mm", "LED2", 156.0, 177.0, 0.0),
        ("LED_SMD:LED_WS2812B-Mini_PLCC4_3.5x3.5mm", "LED3", 167.0, 177.0, 0.0),
        ("Capacitor_SMD:C_0603_1608Metric", "C21", 174.0, 177.0, 0.0),
        ("LED_SMD:LED_WS2812B-Mini_PLCC4_3.5x3.5mm", "LED4", 181.0, 177.0, 0.0),
        ("Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical", "J5", 191.0, 177.0, 90.0),
        ("Button_Switch_SMD:SW_SPST_TL3342", "SW1", 205.0, 168.0, 0.0),
        ("Button_Switch_SMD:SW_SPST_TL3342", "SW2", 215.0, 168.0, 0.0),
        ("Button_Switch_SMD:SW_SPST_TL3342", "SW3", 205.0, 177.0, 0.0),
        ("Button_Switch_SMD:SW_SPST_TL3342", "SW4", 215.0, 177.0, 0.0),
        # Left 20W Amp + Zobel (upper-right)
        ("Resistor_SMD:R_0603_1608Metric", "R3", 168.0, 106.0, 0.0),
        ("Resistor_SMD:R_0603_1608Metric", "R4", 168.0, 111.0, 0.0),
        ("Capacitor_SMD:C_0805_2012Metric", "C6", 168.0, 116.0, 0.0),
        ("Capacitor_SMD:C_1206_3216Metric", "C7", 168.0, 121.0, 0.0),
        ("Capacitor_SMD:C_1206_3216Metric", "C5", 177.0, 106.0, 0.0),
        ("Capacitor_SMD:C_0805_2012Metric", "C9", 177.0, 111.0, 0.0),
        ("Resistor_SMD:R_0603_1608Metric", "R5", 177.0, 116.0, 0.0),
        ("Resistor_SMD:R_0603_1608Metric", "R6", 177.0, 121.0, 0.0),
        ("Resistor_SMD:R_1206_3216Metric", "R24", 186.0, 122.0, 0.0),
        ("Capacitor_SMD:C_0805_2012Metric", "C28", 194.0, 122.0, 0.0),
        ("Package_TO_SOT_THT:TO-220-5_P3.4x3.7mm_StaggerOdd_Lead3.8mm_Vertical", "U3", 193.0, 110.0, 0.0),
        ("Capacitor_THT:CP_Radial_D12.5mm_P5.00mm", "C8", 209.0, 112.0, 0.0),
        ("TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-2_1x02_P5.00mm_Horizontal", "J2", 225.0, 119.0, 90.0),
        # Right 20W Amp + Zobel (middle-right)
        ("Resistor_SMD:R_0603_1608Metric", "R13", 190.0, 128.0, 0.0),
        ("Resistor_SMD:R_0603_1608Metric", "R14", 190.0, 133.0, 0.0),
        ("Capacitor_SMD:C_0805_2012Metric", "C16", 190.0, 138.0, 0.0),
        ("Capacitor_SMD:C_1206_3216Metric", "C17", 199.0, 128.0, 0.0),
        ("Capacitor_SMD:C_1206_3216Metric", "C15", 199.0, 133.0, 0.0),
        ("Capacitor_SMD:C_0805_2012Metric", "C19", 199.0, 138.0, 0.0),
        ("Resistor_SMD:R_0603_1608Metric", "R15", 208.0, 128.0, 0.0),
        ("Resistor_SMD:R_0603_1608Metric", "R16", 208.0, 133.0, 0.0),
        ("Resistor_SMD:R_1206_3216Metric", "R25", 208.0, 138.0, 0.0),
        ("Capacitor_SMD:C_0805_2012Metric", "C29", 216.0, 138.0, 0.0),
        ("Package_TO_SOT_THT:TO-220-5_P3.4x3.7mm_StaggerOdd_Lead3.8mm_Vertical", "U4", 206.0, 152.0, 0.0),
        ("Capacitor_THT:CP_Radial_D12.5mm_P5.00mm", "C18", 222.0, 138.0, 0.0),
        ("TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-2_1x02_P5.00mm_Horizontal", "J3", 225.0, 158.0, 90.0),
    ]
    for fp_id, ref, x_mm, y_mm, rot in placements:
        server.place_footprint(PROJECT, fp_id, ref, x_mm, y_mm, rot)
        log_event("place_footprint", f"{ref} ({fp_id}) at ({x_mm}, {y_mm})")

    drc = server.run_drc(PROJECT)
    log_event("run_drc", f"DRC success={drc['success']} exit_code={drc['exit_code']}")
    return drc


if __name__ == "__main__":
    erc_result = build_schematic()
    erc_violations = [
        v
        for sheet in erc_result["report"].get("sheets", [])
        for v in sheet.get("violations", [])
    ]
    print(f"ERC: success={erc_result['success']} violations={len(erc_violations)}")
    for v in erc_violations:
        print(
            "  ERC:",
            v["type"],
            v["severity"],
            v["description"],
            [i["description"] for i in v.get("items", [])],
        )

    if erc_result["success"]:
        drc_result = place_pcb()
        rep = drc_result["report"]
        counts = Counter(
            (v["type"], v["severity"], v["description"])
            for v in rep.get("violations", [])
        )
        print(
            f"DRC: unconnected={len(rep.get('unconnected_items', []))} "
            f"parity={len(rep.get('schematic_parity', []))} "
            f"violations={len(rep.get('violations', []))}"
        )
        for k, cnt in counts.items():
            print(" ", k, "x", cnt)
        for v in rep.get("violations", [])[:25]:
            print(
                "  DETAIL:",
                v["type"],
                v["severity"],
                [i["description"] for i in v.get("items", [])],
            )
