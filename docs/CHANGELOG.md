# Changelog

## 0.2.0 - Unreleased

- Added deterministic offline calculators for Ohm's law, loaded voltage
  dividers, LED series resistors, and first-order RC filters.
- Added preliminary footprint-based board-outline fitting and support for
  45-degree PCB footprint placement.
- Expanded offline training inputs with local KiCad 10 manuals and
  license-reviewed reference projects; added source and artifact hashes to
  training manifests.
- Added an NVIDIA-CUDA-only runtime confirmation and a repeatable offline
  training/evaluation guide.
- Added an opt-in GitHub reference downloader that records licenses and commit
  revisions; downloaded KiCad projects are automatically included in later
  training runs.
- Added source-held-out validation, an 80% next-token target, bounded early
  stopping, graceful Ctrl+C saves, and ingestion of verified local failure
  corrections.
- Clarified standards applicability and that generated designs require
  independent electrical, ERC/DRC, mechanical, and compliance review.

See [RELEASING.md](./RELEASING.md) for the version/tag workflow and
[training-data/README.md](./training-data/README.md) for data provenance.
