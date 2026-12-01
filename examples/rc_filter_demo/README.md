# RC connectivity smoke test

This two-component schematic exercises symbol lookup, schematic editing,
footprint placement, BOM export, and KiCad 10 ERC/DRC through the MCP server.
The two unused resistor/capacitor pins are explicitly marked no-connect so the
test schematic has no ERC violations.

The PCB contains two placed footprints with schematic-matched values, library
IDs, and pad nets; the shared net is routed. KiCad 10 ERC and DRC (including
schematic parity) pass with zero reported issues. This is a tooling smoke test,
not a functional filter or a certified design.
