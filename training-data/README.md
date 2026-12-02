# Offline training data sources

The folders `public-kicad/` and `manuals/` contain local downloads and are
intentionally ignored by Git. Native KiCad projects under `public-kicad/` are
automatically included in later training runs; other local project folders must
be supplied with `--reference-project`.

## KiCad 10.0 documentation

Official English HTML manuals are downloaded from
<https://docs.kicad.org/10.0/en/>. KiCad states that its documentation is
available under GPL-3.0-or-later or CC-BY-3.0-or-later:
<https://www.kicad.org/about/licenses/>.

## Public reference designs

These repositories were selected because the repository metadata and license
files identify permissive licenses. Revisions are pinned locally for
reproducibility:

- [jenschr/Teensy-4.1-example](https://github.com/jenschr/Teensy-4.1-example),
  MIT, commit `a7e3cfd42aca4e23044e6c7e0fd882279ae39501`.
- [atoomnetmarc/IoT12](https://github.com/atoomnetmarc/IoT12), Apache-2.0,
  commit `b0c42ac1d19af167508d34c535844f63e461c625`.
- [BitwiseAjeet/ESP32_BASED_PCB-KiCAD](https://github.com/BitwiseAjeet/ESP32_BASED_PCB-KiCAD),
  MIT, commit `0131e6f06a00f1f60868b41e8abaac92b4306551`.
- [ronaldsieber/ESP32SmartBoard_PCB](https://github.com/ronaldsieber/ESP32SmartBoard_PCB),
  MIT, commit `d3ab7d2b08fdf72947c1045883be9a8dc8c0009f`.
- [abhishekxece/ESP32-S3_PCB_DESIGN](https://github.com/abhishekxece/ESP32-S3_PCB_DESIGN),
  MIT, commit `1cd255f34e5bdc20dfac27b4e6c0b3cfd85ddf55`.
- [prox1602/esp32-c3-mini-quadcopter](https://github.com/prox1602/esp32-c3-mini-quadcopter),
  MIT, commit `4185950dfe49c0ee5ba3527e3388adf2dd474c84`.
- [CK20000/STM32-Digital-Twin-Project-Status-Architecture](https://github.com/CK20000/STM32-Digital-Twin-Project-Status-Architecture),
  MIT, commit `7a29c37891938a6c4d24617f7181a13ebf66c777`.
- [futureshocked/KicadLikeAPro-Project-3-BACEE](https://github.com/futureshocked/KicadLikeAPro-Project-3-BACEE),
  MIT, commit `9fb0697192d82b12d06bf463165afd2e96eee790`.
- [plushugh/rp2040-kb-starter](https://github.com/plushugh/rp2040-kb-starter),
  MIT, commit `314ca821cad3a9e70d2b3ec12a852e0b2c035e0d`.

Retain each repository's license and attribution files. Review each project's
license and contents before distributing any derived model or source material.
GitHub-discovered repositories also keep a `.training-source.json` file with
the discovery query, SPDX license, pinned commit, and source URL.

## Verified design feedback

Put confirmed failure-and-correction records in `feedback/` using the format in
[feedback/README.md](./feedback/README.md). The trainer includes those records
in future runs and records their content hashes in the training manifest.
Unverified failures alone should not be used as training examples.

## Standards and accuracy

The project guides name relevant KiCad, IPC, IEC, IEEE, and regional regulatory
references. There is no single applicable set of "all standards": applicability
depends on the product, target markets, voltage, radio functions, and
manufacturing process. Full IEEE, IEC, and IPC standards are generally
copyrighted; do not download or train on restricted full text unless you have
the required rights. Use official freely available scope/abstract material or
licensed local copies, and ask for the relevant standard when a design decision
depends on one.

Training examples and model responses are not proof of correctness. Verify
components against their exact datasheets and KiCad libraries, run schematic
rule checks and ERC/DRC, and obtain qualified engineering and compliance review
where required. These checks do not certify regulatory compliance.
