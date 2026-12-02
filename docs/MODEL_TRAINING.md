# Offline KiCad model training and stabilization

## What this trainer does

`kicad-mcp-train` fine-tunes a local causal-language model with a CUDA QLoRA
adapter. It does not train a model from scratch, download base weights, or call
online AI. Each run starts a **new adapter from the selected base model**; it
does not resume or continue the previous adapter.

The local Ollama model (`kicad-offline`) and the Transformers/PEFT adapter are
separate artifacts. The chat bridge can use local deterministic MCP tools and
local documentation retrieval, but it does not automatically load a PEFT
adapter into Ollama. Do not call an adapter production-ready until its actual
inference path has been tested.

No model can be guaranteed 100% electrically accurate. The goal is repeatable,
measurable improvement on a fixed test set, backed by deterministic
calculations, datasheets, KiCad libraries, ERC/DRC, and engineering review.

## Local training corpus

The recommended corpus is deliberately local and traceable:

- Official KiCad 10.0 manuals in `training-data\manuals\KiCad-10.0`.
- Local design-rule, PCB, and EDA failure-mode guides in the repository.
- KiCad MCP tool descriptions and workflow text extracted at training time.
- Reference project summaries from selected local KiCad projects.
- The source URLs, licenses, and pinned Git commits are recorded in
  [training-data/README.md](./training-data/README.md).

Training converts schematics to compact component/footprint/wire/label/page
summaries; it does not make the model a circuit simulator. Standards are
product- and market-specific. The included guides contain selected identifiers
and workflow, not the complete body of every IEEE/IEC/IPC standard. Do not
include restricted standards text unless you have the right to use it.

Use the direct `--reference-schematic` option when the project directory has a
locked or unreadable PCB file. Use only project data and documentation you are
authorized to train on.

## Add other designs (ESP32 Mini and future projects)

The trainer has no board-family allowlist: pass any readable local KiCad project
directory with `--reference-project`, and repeat the option to add more projects.
For example, after downloading an ESP32-C3 Mini/SuperMini KiCad project from a
source whose license permits this use, add its local path:

```powershell
--reference-project ".\training-data\public-kicad\ESP32-C3-Mini-Reference"
```

Keep the project's license and source/revision information. The current
extractor summarizes KiCad schematics, PCB layout counts, project rules,
README files, CSV BOMs, and ERC/DRC reports; it does not ingest every file,
read schematic PDFs or datasheet PDFs into the training corpus, or verify that
a reference design is electrically correct. Put datasheets and project
requirements alongside the design and search them locally during design. For a
new ESP32 Mini board, provide the exact module variant, its official datasheet,
power/USB/programming requirements, pin assignments, enclosure, and fabricator
limits. Verify the selected symbol and footprint against those exact sources;
similar ESP32 boards can have different pinouts and antenna keepouts.

### Find references online before training (optional)

To let the tool search GitHub without supplying repository URLs, explicitly run
the downloader first, or enable `--auto-discover-github` in the training
command. These explicit discovery options use the internet; fine-tuning itself
remains offline:

```powershell
.\.venv\Scripts\python.exe -m kicad_mcp.fetch_references `
  --query "ESP32 KiCad PCB project license:MIT" `
  --query "ESP32 mini PCB license:MIT" `
  --max-repositories 2
```

The downloader only accepts public repositories under 100 MB that GitHub
identifies with an allowlisted permissive SPDX license (MIT, Apache-2.0, BSD,
ISC, CC0, or Unlicense), and that contain native KiCad project files. It does
not execute repository code or follow project symlinks. Each retained reference
includes its license, search query, URL, discovery date, and pinned commit in
`.training-source.json`. Keep the downloaded repository and its license file.
If a search finds no qualifying KiCad project, choose a more specific query or
add a project you have permission to use with `--reference-project`.

The trainer automatically discovers native KiCad projects under
`training-data\public-kicad`; no per-repository path is needed after download.
You may still add any other local project with a repeated `--reference-project`
argument. The training manifest records the discovered repositories and their
commit/license metadata.

## One-command automatic training (Windows)

Run training with `--auto-discover-github` to search before fine-tuning. The
built-in topics cover ESP32, STM32, Arduino, and RP2040. You can append more
topics with repeated `--github-reference-query` arguments. Search is bounded:
one repository per topic by default, up to six per invocation, and each
repository must be under 100 MB with an allowlisted license and native KiCad files.
GitHub contains too many projects to guarantee an exhaustive search; use a
specific query for any additional MCU, robotics, audio, or power-supply family.

The command below stays on the NVIDIA GPU and continues until you press
**Ctrl+C** or held-out next-token accuracy reaches **80%**. Ctrl+C is handled
gracefully: it evaluates and saves the current adapter and manifest. Normal
completion restores the best validation checkpoint. If you omit
`--until-stopped`, training is bounded to 100 steps by default and also stops
on the validation target or a validation plateau.

```powershell
# Confirm the NVIDIA driver sees the discrete GPU.
nvidia-smi

# Confirm this environment's PyTorch sees and names the NVIDIA CUDA device.
.\.venv\Scripts\python.exe -c "import torch; assert torch.cuda.is_available(), 'CUDA unavailable'; print(torch.cuda.get_device_name(torch.cuda.current_device()))"

$env:HF_HUB_OFFLINE = "1"
$env:TRANSFORMERS_OFFLINE = "1"

.\.venv\Scripts\python.exe -m kicad_mcp.training `
  --auto-discover-github `
  --github-reference-query "LoRa KiCad PCB license:MIT" `
  --github-max-repositories-per-topic 1 `
  --github-max-total-repositories 6 `
  --until-stopped `
  --target-validation-accuracy 0.8 `
  --eval-steps 25 `
  --model ".\models\Qwen2.5-0.5B-Instruct" `
  --output ".\models\kicad-adapter-exp-01" `
  --docs-root ".\training-data\manuals\KiCad-10.0" `
  --sequence-length 128 `
  --batch-size 2 `
  --gradient-accumulation-steps 4 `
  --reference-project ".\projects\STM32L0-ESP32-Breakout-Board-master" `
  --reference-project ".\projects\ESP32-WROOM-Development-Board-main" `
  --reference-schematic ".\projects\ble_speaker_20w\ble_speaker_20w.kicad_sch" `
  --reference-project ".\training-data\public-kicad\Teensy-4.1-example" `
  --reference-project ".\training-data\public-kicad\IoT12"
```

For each run, the trainer writes `training_manifest.json` into the output
directory. It records source-document and combined-dataset hashes, base-model
and adapter file fingerprints, repository revision/dirty status, source counts,
training/validation sequence counts, effective batch settings, stop reason,
training and validation metrics, runtime, and CUDA device. Pick a fresh output
directory for each experiment; a non-empty output path is rejected.

Review a run's record with:

```powershell
$manifest = Get-Content ".\models\kicad-adapter-exp-01\training_manifest.json" -Raw |
  ConvertFrom-Json
$manifest | Select-Object repository_revision, repository_dirty,
  installed_kicad_document_count, mcp_tool_count, reference_document_count,
  online_reference_sources, feedback_document_count, training_text_count,
  validation_text_count, training_sequence_count, validation_sequence_count,
  training_steps_completed, training_stop_reason, training_loss,
  validation_loss, validation_token_accuracy, target_validation_accuracy_reached,
  training_runtime_seconds, cuda_device
```

The 80% target is **exact next-token accuracy on held-out documents**, not
80%-correct circuit designs, and it cannot prove electrical accuracy. A model
may not reach it; in `--until-stopped` mode, stop it manually when you are ready.
Validation loss/accuracy and a manual KiCad engineering test set are more useful
than training loss alone. See the limitations and review loop below.

## Teaching from verified mistakes

The initial corpus includes the EDA failure-mode guide and any ERC/DRC `.rpt`
files found in reference projects. Future runs also ingest Markdown, text,
JSON, and report files under `training-data\feedback`. For each confirmed
mistake, add a record describing the failure, root cause, corrected rule,
evidence, and passing regression check; the format is in
[training-data/feedback/README.md](./training-data/feedback/README.md). Do not
train on an unverified wrong answer by itself. Feedback is used on the next run;
it cannot change an adapter already trained.

## Repeatable trial-and-evaluation loop

1. **Freeze a baseline.** Keep the base model and a fixed set of test scenarios.
   Record the baseline outputs before changing data or training settings.
2. **Change one factor per run.** Examples: add one licensed project, adjust
   `--max-steps`, or adjust sequence length. Give each run a new output
   directory (`exp-02`, `exp-03`, etc.); do not overwrite a run you may need to
   compare.
3. **Use and monitor the NVIDIA GPU.** The trainer is CUDA-only: CUDA selects
   the NVIDIA GPU, not Intel integrated graphics, and the trainer has no CPU
   fallback. It prints the selected NVIDIA model and `cuda:N` index before
   training; the same device is recorded in the manifest. Start with sequence
   length 128, micro-batch 2, and gradient accumulation 4 on the 4 GB GTX 1650
   profile. If CUDA OOM occurs,
   lower `--batch-size` first, then sequence length (minimum 64); close other
   GPU workloads. `nvidia-smi` can monitor utilization, memory, and temperature.
   Do not force 100% utilization: a small model or input pipeline may not
   saturate the GPU, and thermal/memory headroom is more important.
4. **Evaluate on held-out scenarios.** Do not use the same reference project as
   both the only training evidence and the only test. Keep separate examples
   covering:
   - Ohm's law, loaded dividers, LED current limiting, and RC filters;
   - component pin/footprint verification against exact datasheets and local
     KiCad libraries;
   - schematic edits, 45-degree PCB footprint placement, and preliminary
     outline fitting;
   - applicable standards questions that require the assistant to ask about
     product and market instead of inventing a universal rule.
5. **Compare against deterministic ground truth.** Recalculate numeric answers
   with the MCP calculators; check generated schematics with schematic-rule
   checks and KiCad ERC; check boards with DRC; confirm pinouts, ratings,
   tolerances, mechanical constraints, and standard editions from their sources.
   Record pass/fail and unresolved issues for each held-out scenario.
6. **Promote only repeatable improvements.** Keep an experiment only if it
   improves held-out results without regressions or new high-severity issues.
   Repeat evaluation after changing the corpus or settings. If performance is
   inconsistent, retain the previous known-good adapter and try a smaller,
   cleaner, better-sourced corpus before increasing training steps.
7. **Release deliberately.** Review the manifest and data licenses, run the
   full tests, document results in `CHANGELOG.md`, and tag only a committed,
   clean release as described in [RELEASING.md](./RELEASING.md).

The trainer reports held-out next-token accuracy and restores the best
validation checkpoint on normal completion, but does not calculate
circuit-design task accuracy or certify electrical correctness. The 80% target
is a language-model metric only. Until a dedicated, versioned engineering
evaluation set and the adapter's actual inference path have been tested, treat
a new adapter as experimental, not released or electrically validated.
