from __future__ import annotations

import argparse
import ast
import json
import os
import re
from pathlib import Path
from typing import Iterable


_KICAD_WORKFLOW = """KiCad design workflow:
Keep schematic/PCB generation, ERC/DRC checks, and local inference offline by default;
external datasheet or BOM availability lookups are separate and opt-in.
Think and ask before designing: before creating a project or placing parts, review a
complete subsystem checklist and ask the user to confirm missing choices so essentials
are never forgotten—(1) power source (battery cells/voltage, BMS/charger, USB-C/DC-in)
and a physical power button/switch, (2) MCU/radio and programming interface (USB-C UART,
BOOT/RESET), (3) main functional stage (mono vs. stereo, wattage, Hi-Fi I2S DAC, loads),
(4) UI and I/O (tactile buttons for play/pair/vol/mode, AUX-in, status/RGB LEDs),
(5) protection and stability (fuses, ORing diodes, USB ESD, amp Zobel networks), and
(6) enclosure size, M3 mounting holes, copper layers, fabricator DRC limits, and
target-market regulatory standards.
Create the project, add library symbols, wire local connections with standardized
90-degree orthogonal (horizontal/vertical Manhattan) wires using KiCad's default
wire width (stroke_width=0, never diagonal/45-degree), never overlap components,
wires, Reference/Value text, net labels, or power symbols, and keep everything inside
the schematic page boundary (choosing A3/larger paper or extra sheets when needed).
Orient schematic symbols with rotation so pins face signal/current flow and wires never
cross symbol bodies; place Reference/Value text horizontally outside symbol bodies;
use outward wire stubs with right-justified (180-degree) labels on left-facing pins so
text never overlaps IC bodies or pin names; share a single KiCad global power symbol
(power:GND, power:+3V3, power:+5V, power:+BATT, power:VBUS, power:PWR_FLAG) across
stacked or adjacent power/GND pins on clean stubs instead of stacking duplicate symbols
or using plain text labels for power/ground rails; reserve net labels for cross-block
signal buses; size SMD packages for voltage/DC-bias/power ratings (0603 signals/3.3V-5V
decoupling, 0805 audio coupling/50V snubbers, 1206 10uF-22uF bulk MLCCs and Zobel
resistors, SMB 3A diodes, 1812 3A fuses), and assign footprints in the schematic.
Apply premium hardware practices: dedicated I2S DAC for audio quality, Zobel stability
networks on power amplifier outputs, USB-C 5.1k CC resistors with ESD protection, M3
mounting holes, and explicit BMS/charger safety for Li-ion batteries. Search supplied
project datasheets and requirements before choosing component ratings or electrical
limits. Board width and height come from enclosure and mechanical requirements; there is
no universal regulatory board-size standard. For a single-sided board, route only one
copper side. Multilayer boards use an even copper stack from 2 to 32 layers and need
intentional layer assignments and stackup review. Search supplied manufacturer capability documents, configure DRC clearances, widths,
vias, and board-edge constraints from those sourced values, then run ERC/DRC after edits.
Proactively analyze electrical, thermal, schematic-clarity, PCB-DFM/DRC, EMI/RF, and
battery/power safety failure modes with likelihood/severity (High/Medium/Low) while
designing, fix schematic/placement/sizing issues immediately, and flag remaining manual
routing, heatsinking, BMS/charger, and compliance actions. Review every finding,
correct the design, and rerun the checks. Export manufacturing files only after DRC passes. ERC/DRC do not
certify regulatory compliance. This MCP server does not autoroute copper or expose every
KiCad GUI operation; never claim an unsupported operation was completed."""


def build_training_texts(
    documents: Iterable[tuple[str, str]], chunk_chars: int = 1200
) -> list[str]:
    if chunk_chars < 100:
        raise ValueError("chunk_chars must be at least 100.")

    examples: list[str] = []
    for source, content in documents:
        normalized = " ".join(content.split())
        for start in range(0, len(normalized), chunk_chars):
            chunk = normalized[start : start + chunk_chars]
            if chunk:
                examples.append(
                    f"### KiCad 10 reference\nSource: {Path(source).name}\n{chunk}"
                )
    if not examples:
        raise ValueError(
            "No KiCad documentation text was found. Install local KiCad docs or "
            "set KICAD_DOC_ROOT."
        )
    return examples


def extract_mcp_tool_docs(source: str) -> list[tuple[str, str]]:
    module = ast.parse(source)
    references: list[tuple[str, str]] = []
    for node in module.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        is_mcp_tool = any(
            isinstance(decorator, ast.Call)
            and isinstance(decorator.func, ast.Attribute)
            and decorator.func.attr == "tool"
            and isinstance(decorator.func.value, ast.Name)
            and decorator.func.value.id == "mcp"
            for decorator in node.decorator_list
        )
        description = ast.get_docstring(node)
        if not is_mcp_tool or not description:
            continue
        parameter_names = [
            argument.arg
            for argument in (
                node.args.posonlyargs + node.args.args + node.args.kwonlyargs
            )
        ]
        reference = (
            f"KiCad MCP tool: {node.name}({', '.join(parameter_names)})\n"
            f"{description}"
        )
        references.append((f"{node.name}.tool", reference))
    return references


def _load_mcp_tool_docs() -> list[tuple[str, str]]:
    source_path = Path(__file__).with_name("server.py")
    source = source_path.read_text(encoding="utf-8")
    references = extract_mcp_tool_docs(source)
    if not references:
        raise RuntimeError(f"No KiCad MCP tool descriptions found in {source_path}.")
    return references


def _strip_sexpr_block(content: str, block_name: str) -> str:
    marker = f"({block_name}"
    start = content.find(marker)
    if start < 0:
        return content
    depth = 0
    in_string = False
    escaped = False
    for idx in range(start, len(content)):
        ch = content[idx]
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_string:
            escaped = True
            continue
        if ch == '"':
            in_string = not in_string
            continue
        if in_string:
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return content[:start] + content[idx + 1 :]
    return content[:start]


def _summarize_kicad_schematic(path: Path, project_name: str) -> str:
    content = path.read_text(encoding="utf-8", errors="replace")
    body = _strip_sexpr_block(content, "lib_symbols")
    paper_match = re.search(r'\(paper\s+"?([^"\s\)]+)"?\)', body)
    paper = paper_match.group(1) if paper_match else "unknown"
    wire_count = len(re.findall(r'\(wire\b', body))
    label_names = sorted(
        {m.group(1) for m in re.finditer(r'\((?:label|global_label)\s+"([^"]+)"', body)}
    )
    power_rails: set[str] = set()
    components: list[str] = []

    for block in re.split(r'(?=(?:\n|^)[ \t]*\(symbol\b)', body):
        lib_match = re.search(r'\(lib_id\s+"([^"]+)"\)', block)
        if not lib_match:
            continue
        lib_id = lib_match.group(1)
        ref_match = re.search(r'\(property\s+"Reference"\s+"([^"]*)"', block)
        val_match = re.search(r'\(property\s+"Value"\s+"([^"]*)"', block)
        fp_match = re.search(r'\(property\s+"Footprint"\s+"([^"]*)"', block)
        ref = ref_match.group(1) if ref_match else "?"
        val = val_match.group(1) if val_match else ""
        fp = fp_match.group(1) if fp_match else ""
        if lib_id.startswith("power:") or ref.startswith("#"):
            power_rails.add(lib_id)
        else:
            components.append(f"{ref}: {val} ({lib_id}, footprint={fp or 'none'})")

    lines = [
        f"Reference KiCad schematic summary ({project_name} / {path.name}):",
        f"Paper={paper}, PhysicalComponents={len(components)}, Wires={wire_count}, "
        f"PowerSymbols={sorted(power_rails)}, SignalLabels={label_names[:40]}",
        "Components: " + "; ".join(components[:80]),
    ]
    return "\n".join(lines)


def _summarize_kicad_pcb_and_project(project_dir: Path) -> list[tuple[str, str]]:
    docs: list[tuple[str, str]] = []
    project_name = project_dir.name
    for pcb_path in sorted(project_dir.rglob("*.kicad_pcb")):
        text = pcb_path.read_text(encoding="utf-8", errors="replace")
        fp_count = len(re.findall(r'\((?:footprint|module)\s+"', text))
        track_count = len(re.findall(r'\((?:segment|arc)\b', text))
        via_count = len(re.findall(r'\(via\b', text))
        zone_count = len(re.findall(r'\(zone\b', text))
        layers = re.findall(r'\(\d+\s+"([^"]+\.Cu)"', text)
        summary = (
            f"Reference KiCad PCB summary ({project_name} / {pcb_path.name}): "
            f"CopperLayers={len(layers)} ({layers}), Footprints={fp_count}, "
            f"TrackSegments={track_count}, Vias={via_count}, Zones={zone_count}"
        )
        docs.append((f"{project_name}/{pcb_path.name}.summary", summary))

    for pro_path in sorted(project_dir.rglob("*.kicad_pro")):
        try:
            data = json.loads(pro_path.read_text(encoding="utf-8", errors="replace"))
        except json.JSONDecodeError:
            continue
        rules = data.get("board", {}).get("design_settings", {}).get("rules", {})
        net_defaults = data.get("net_settings", {}).get("classes", [{}])[0]
        summary = (
            f"Reference KiCad project rules ({project_name} / {pro_path.name}): "
            f"rules={json.dumps(rules, sort_keys=True)}, "
            f"default_netclass={json.dumps(net_defaults, sort_keys=True)}"
        )
        docs.append((f"{project_name}/{pro_path.name}.summary", summary))
    return docs


def extract_reference_project_docs(project_dir: Path) -> list[tuple[str, str]]:
    """Extract compact, structured engineering summaries from a local KiCad reference project."""
    resolved = Path(project_dir).expanduser()
    if not resolved.is_dir():
        raise FileNotFoundError(
            f"Reference KiCad project directory was not found: {resolved}"
        )
    project_name = resolved.name
    docs: list[tuple[str, str]] = []

    for readme_path in sorted(resolved.rglob("README.md")):
        text = readme_path.read_text(encoding="utf-8", errors="replace").strip()
        if text:
            docs.append((f"{project_name}/{readme_path.name}", text[:8000]))

    for sch_path in sorted(resolved.rglob("*.kicad_sch")):
        docs.append(
            (
                f"{project_name}/{sch_path.name}.summary",
                _summarize_kicad_schematic(sch_path, project_name),
            )
        )

    docs.extend(_summarize_kicad_pcb_and_project(resolved))

    for report_path in sorted(resolved.rglob("*.rpt")):
        text = report_path.read_text(encoding="utf-8", errors="replace").strip()
        if text:
            docs.append((f"{project_name}/{report_path.name}", text[:4000]))

    for csv_path in sorted(resolved.rglob("*.csv")):
        if "bom" in csv_path.name.lower():
            text = csv_path.read_text(encoding="utf-8", errors="replace").strip()
            if text:
                docs.append((f"{project_name}/{csv_path.name}", text[:4000]))

    if not docs:
        raise ValueError(
            f"No KiCad schematic, PCB, README, BOM, or ERC/DRC files found in {resolved}"
        )
    return docs


def _load_training_documents(
    reference_projects: Iterable[Path] = (),
) -> tuple[list[tuple[str, str]], int]:
    from .server import _load_kicad_docs_index

    guides: list[tuple[str, str]] = []
    try:
        documents = list(_load_kicad_docs_index())
    except FileNotFoundError:
        documents = []
        repository_root = Path(__file__).parents[2]
        fallback_paths = [
            repository_root / "README.md",
            repository_root / "examples" / "rc_filter_demo" / "README.md",
        ]
        guides = [
            (str(path), path.read_text(encoding="utf-8"))
            for path in fallback_paths
            if path.is_file()
        ]
        if not guides:
            raise FileNotFoundError(
                "No local KiCad documentation or repository KiCad guides were "
                "found; provide KICAD_DOC_ROOT before training."
            )
    kicad_document_count = len(documents)
    repo_root = Path(__file__).parents[2]
    for doc_name in (
        "KICAD_DESIGN_RULES.md",
        "PCB_DESIGN_GUIDE.md",
        "EDA_AI_FAILURE_MODES_AND_LIBRARY_GUIDE.md",
    ):
        doc_path = repo_root / doc_name
        if doc_path.is_file():
            documents.append((str(doc_path), doc_path.read_text(encoding="utf-8")))
    documents.extend(guides)
    documents.extend(_load_mcp_tool_docs())
    documents.append(("KiCad design workflow", _KICAD_WORKFLOW))
    for project_dir in reference_projects:
        documents.extend(extract_reference_project_docs(project_dir))
    return documents, kicad_document_count


def _validate_local_model_directory(model_path: str) -> Path:
    directory = Path(model_path).expanduser()
    if not directory.is_dir():
        raise FileNotFoundError(
            "The base model must be an existing local directory; Hugging Face "
            "Hub downloads are disabled."
        )
    if not (directory / "config.json").is_file():
        raise ValueError(f"Local model directory has no config.json: {directory}")
    has_weights = any(
        (directory / filename).is_file()
        for filename in (
            "model.safetensors",
            "pytorch_model.bin",
            "model.safetensors.index.json",
            "pytorch_model.bin.index.json",
        )
    )
    if not has_weights:
        raise ValueError(
            f"No supported model weight files were found in {directory}."
        )
    return directory.resolve()


def _train(args: argparse.Namespace) -> None:
    if args.docs_root:
        os.environ["KICAD_DOC_ROOT"] = str(args.docs_root)

    model_directory = _validate_local_model_directory(args.model)
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"

    try:
        import torch
        from datasets import Dataset
        from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
        from transformers import (
            AutoModelForCausalLM,
            AutoTokenizer,
            BitsAndBytesConfig,
            DataCollatorForLanguageModeling,
            Trainer,
            TrainingArguments,
        )
    except ImportError as error:
        raise RuntimeError(
            "Training dependencies are missing. Install the 'training' extra and "
            "a CUDA-enabled PyTorch build."
        ) from error

    if not torch.cuda.is_available():
        raise RuntimeError(
            "CUDA is not available. Install a CUDA-enabled PyTorch build and verify "
            "that the NVIDIA driver is working."
        )
    if args.sequence_length < 64 or args.sequence_length > 512:
        raise ValueError("sequence_length must be between 64 and 512 for this profile.")
    if args.max_steps < 1:
        raise ValueError("max_steps must be at least 1.")

    reference_projects = [Path(p).expanduser().resolve() for p in args.reference_project]
    reference_docs = [
        doc for project_dir in reference_projects for doc in extract_reference_project_docs(project_dir)
    ]
    source_documents, kicad_document_count = _load_training_documents(reference_projects)
    training_texts = build_training_texts(source_documents, args.chunk_chars)
    dataset = Dataset.from_dict({"text": training_texts})

    tokenizer = AutoTokenizer.from_pretrained(
        str(model_directory),
        local_files_only=True,
    )
    if tokenizer.eos_token_id is None:
        raise RuntimeError(
            "The selected base model tokenizer must define an EOS token."
        )
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    tokenized = dataset.map(
        lambda batch: tokenizer(
            [text + tokenizer.eos_token for text in batch["text"]],
            truncation=False,
        ),
        batched=True,
        remove_columns=["text"],
    )

    def group_texts(batch: dict[str, list[list[int]]]) -> dict[str, list[list[int]]]:
        concatenated = {
            key: [token for sequence in sequences for token in sequence]
            for key, sequences in batch.items()
        }
        total_length = (
            len(concatenated["input_ids"]) // args.sequence_length
        ) * args.sequence_length
        chunks = {
            key: [
                values[index : index + args.sequence_length]
                for index in range(0, total_length, args.sequence_length)
            ]
            for key, values in concatenated.items()
        }
        chunks["labels"] = [sequence[:] for sequence in chunks["input_ids"]]
        return chunks

    tokenized = tokenized.map(group_texts, batched=True)
    if len(tokenized) == 0:
        raise RuntimeError(
            "The local documentation produced no training sequences at the "
            "selected sequence length."
        )

    quantization = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_use_double_quant=True,
        bnb_4bit_compute_dtype=torch.float16,
    )
    model = AutoModelForCausalLM.from_pretrained(
        str(model_directory),
        local_files_only=True,
        quantization_config=quantization,
        device_map={"": torch.cuda.current_device()},
    )
    model.config.use_cache = False
    model = prepare_model_for_kbit_training(
        model,
        use_gradient_checkpointing=True,
        gradient_checkpointing_kwargs={"use_reentrant": False},
    )

    module_names = {
        name.rsplit(".", 1)[-1] for name, _ in model.named_modules()
    }
    target_modules = [
        name
        for name in ("q_proj", "v_proj", "query_key_value", "c_attn")
        if name in module_names
    ]
    if not target_modules:
        raise RuntimeError(
            "The selected base model architecture is unsupported by this compact "
            "training profile. Use a decoder model with q_proj/v_proj or "
            "query_key_value/c_attn attention layers."
        )

    model = get_peft_model(
        model,
        LoraConfig(
            r=4,
            lora_alpha=8,
            lora_dropout=0.05,
            bias="none",
            task_type="CAUSAL_LM",
            target_modules=target_modules,
        ),
    )
    if hasattr(model, "enable_input_require_grads"):
        model.enable_input_require_grads()
    model.print_trainable_parameters()

    output_dir = Path(args.output).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    trainer = Trainer(
        model=model,
        args=TrainingArguments(
            output_dir=str(output_dir),
            max_steps=args.max_steps,
            per_device_train_batch_size=1,
            gradient_accumulation_steps=8,
            learning_rate=2e-4,
            fp16=True,
            gradient_checkpointing=True,
            gradient_checkpointing_kwargs={"use_reentrant": False},
            logging_steps=5,
            save_steps=min(args.max_steps, 50),
            save_total_limit=2,
            optim="paged_adamw_8bit",
            report_to="none",
            remove_unused_columns=False,
        ),
        train_dataset=tokenized,
        data_collator=DataCollatorForLanguageModeling(
            tokenizer=tokenizer,
            mlm=False,
        ),
    )
    trainer.train()
    model.save_pretrained(output_dir)
    tokenizer.save_pretrained(output_dir)

    manifest = {
        "base_model": str(model_directory),
        "adapter_directory": str(output_dir),
        "training_scope": (
            "local KiCad docs, KiCad MCP tool descriptions, and reference KiCad projects"
            if reference_projects
            else "local KiCad docs and KiCad MCP tool descriptions only"
        ),
        "installed_kicad_document_count": kicad_document_count,
        "mcp_tool_count": len(_load_mcp_tool_docs()),
        "reference_projects": [str(path) for path in reference_projects],
        "reference_document_count": len(reference_docs),
        "training_text_count": len(training_texts),
        "max_steps": args.max_steps,
        "cuda_device": torch.cuda.get_device_name(torch.cuda.current_device()),
        "retrieval_recommended": True,
    }
    (output_dir / "training_manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(manifest, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="CUDA LoRA fine-tuning using only local KiCad documentation."
    )
    parser.add_argument(
        "--model",
        required=True,
        help="Path to an existing local causal model directory; downloads are disabled.",
    )
    parser.add_argument(
        "--output",
        required=True,
        help="Directory for the KiCad LoRA adapter and training manifest.",
    )
    parser.add_argument(
        "--docs-root",
        type=Path,
        help="Local KiCad documentation directory; defaults to KICAD_DOC_ROOT "
        "or the detected KiCad installation.",
    )
    parser.add_argument(
        "--reference-project",
        action="append",
        type=Path,
        default=[],
        help="Optional local KiCad reference project directory to include in training.",
    )
    parser.add_argument("--max-steps", type=int, default=100)
    parser.add_argument("--sequence-length", type=int, default=256)
    parser.add_argument("--chunk-chars", type=int, default=1200)
    _train(parser.parse_args())


if __name__ == "__main__":
    main()
