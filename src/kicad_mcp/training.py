from __future__ import annotations

import argparse
import ast
import hashlib
import inspect
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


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
PCB footprint rotations, including 45 degrees, are allowed when they satisfy
clearance, assembly, and mechanical constraints; the schematic-wire angle rule
does not restrict PCB footprint rotation.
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
After placing footprints, use auto_size_board_outline for a preliminary
rectangular fit with margin, then verify enclosure, connector, mounting-hole,
and manufacturer constraints.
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
KiCad GUI operation; never claim an unsupported operation was completed.
Use deterministic circuit calculators for Ohm's law, loaded voltage dividers,
LED series resistors, and first-order RC filters during design. State the
calculator assumptions and use supplied datasheet values and tolerances.
Never promise 100% accuracy or treat reference designs as verified. Confirm
component part numbers, pinouts, ratings, and footprints against the exact
datasheets and installed KiCad libraries; run schematic-rule checks and ERC/DRC,
and report unresolved findings for human engineering review."""

_GITHUB_TRAINING_LICENSES = {
    "Apache-2.0",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "CC0-1.0",
    "ISC",
    "MIT",
    "Unlicense",
}
_GITHUB_REPOSITORY_SIZE_LIMIT_KB = 100_000
_DEFAULT_GITHUB_REFERENCE_QUERIES = (
    "ESP32 Mini PCB license:MIT",
    "STM32 KiCad PCB license:MIT",
    "Arduino KiCad PCB license:MIT",
    "RP2040 KiCad PCB license:MIT",
)


def _contains_native_kicad_project(directory: Path) -> bool:
    native_extensions = {".kicad_pro", ".kicad_sch", ".kicad_pcb"}
    for current, dirs, files in os.walk(directory):
        dirs[:] = [
            name
            for name in dirs
            if name not in {".git", ".venv", "node_modules", "__pycache__"}
        ]
        if any(
            Path(current, filename).suffix.lower() in native_extensions
            and not Path(current, filename).is_symlink()
            for filename in files
        ):
            return True
    return False


def _iter_project_files(project_dir: Path, pattern: str):
    root = project_dir.resolve()
    for path in sorted(root.rglob(pattern)):
        relative_path = path.relative_to(root)
        if (
            path.is_symlink()
            or any(
                part in {".git", ".venv", "node_modules", "__pycache__"}
                for part in relative_path.parts[:-1]
            )
            or not path.resolve().is_relative_to(root)
        ):
            continue
        yield path


def _license_file_name(directory: Path) -> str | None:
    for path in directory.iterdir():
        if path.is_file() and not path.is_symlink() and re.fullmatch(
            r"(?:LICENSE|COPYING)(?:\.[A-Za-z0-9_-]+)?",
            path.name,
            flags=re.IGNORECASE,
        ):
            return path.name
    return None


def discover_kicad_projects(root: Path) -> list[Path]:
    """Find immediate reference roots containing native KiCad designs."""
    resolved_root = root.expanduser().resolve()
    if not resolved_root.is_dir():
        return []

    return [
        candidate.resolve()
        for candidate in sorted(resolved_root.iterdir())
        if candidate.is_dir()
        and candidate.name
        not in {".git", ".venv", "node_modules", "__pycache__"}
        and _contains_native_kicad_project(candidate)
    ]


def download_github_reference_projects(
    queries: Iterable[str],
    destination_root: Path,
    max_repositories: int = 3,
    max_total_repositories: int = 8,
) -> list[dict[str, str | int]]:
    """Find small, permissively licensed GitHub KiCad projects and pin their source."""
    if not 1 <= max_repositories <= 5:
        raise ValueError("max_repositories must be between 1 and 5.")
    if not 1 <= max_total_repositories <= 20:
        raise ValueError("max_total_repositories must be between 1 and 20.")

    root = destination_root.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    downloaded: list[dict[str, str | int]] = []
    seen_repositories: set[str] = set()

    for query in queries:
        if len(downloaded) >= max_total_repositories:
            break
        normalized_query = query.strip()
        if not normalized_query:
            raise ValueError("GitHub reference search queries cannot be empty.")
        api_query = urlencode(
            {
                "q": f"{normalized_query} KiCad",
                "sort": "stars",
                "order": "desc",
                "per_page": 30,
            }
        )
        request = Request(
            f"https://api.github.com/search/repositories?{api_query}",
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": "kicad-mcp-offline-trainer",
            },
        )
        try:
            with urlopen(request, timeout=30) as response:
                search_results = json.loads(response.read().decode("utf-8"))
        except (HTTPError, URLError) as error:
            raise RuntimeError(
                f"GitHub reference search failed for {normalized_query!r}: {error}"
            ) from error

        accepted_for_query = 0
        for repository in search_results.get("items", []):
            if len(downloaded) >= max_total_repositories:
                break
            full_name = repository.get("full_name", "")
            license_spdx = (repository.get("license") or {}).get("spdx_id")
            repository_size = repository.get("size", 0)
            if (
                not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", full_name)
                or full_name in seen_repositories
                or license_spdx not in _GITHUB_TRAINING_LICENSES
                or repository.get("archived")
                or not isinstance(repository_size, int)
                or repository_size > _GITHUB_REPOSITORY_SIZE_LIMIT_KB
            ):
                continue

            repository_path = root / full_name.replace("/", "-")
            if repository_path.exists():
                source_path = repository_path / ".training-source.json"
                if not source_path.is_file():
                    raise FileExistsError(
                        "Refusing to overwrite an existing untracked reference "
                        f"directory: {repository_path}"
                    )
                source_metadata = json.loads(source_path.read_text(encoding="utf-8"))
                if source_metadata.get("repository") != full_name:
                    raise FileExistsError(
                        f"Reference source metadata does not match {repository_path}."
                    )
                license_file = _license_file_name(repository_path)
                if license_file is None:
                    raise RuntimeError(
                        f"Downloaded reference has no retained license file: "
                        f"{repository_path}"
                    )
                source_metadata["license_spdx_id"] = license_spdx
                source_metadata["license_file"] = license_file
                source_path.write_text(
                    json.dumps(source_metadata, indent=2) + "\n",
                    encoding="utf-8",
                )
            else:
                with tempfile.TemporaryDirectory(
                    dir=root, prefix=".github-reference-"
                ) as temporary_directory:
                    clone_path = Path(temporary_directory) / "checkout"
                    git_environment = os.environ.copy()
                    git_environment.update(
                        {
                            "GIT_CONFIG_GLOBAL": os.devnull,
                            "GIT_CONFIG_NOSYSTEM": "1",
                            "GIT_TERMINAL_PROMPT": "0",
                            "GIT_LFS_SKIP_SMUDGE": "1",
                        }
                    )
                    try:
                        subprocess.run(
                            [
                                "git",
                                "clone",
                                "--depth",
                                "1",
                                "--single-branch",
                                f"https://github.com/{full_name}.git",
                                str(clone_path),
                            ],
                            check=True,
                            capture_output=True,
                            text=True,
                            timeout=180,
                            env=git_environment,
                        )
                    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
                        detail = (
                            error.stderr
                            if isinstance(error, subprocess.CalledProcessError)
                            else "clone timed out after 180 seconds"
                        )
                        raise RuntimeError(
                            f"Could not download GitHub reference {full_name}: {detail}"
                        ) from error

                    license_file = _license_file_name(clone_path)
                    if (
                        license_file is None
                        or not _contains_native_kicad_project(clone_path)
                    ):
                        continue

                    revision = subprocess.run(
                        ["git", "rev-parse", "HEAD"],
                        cwd=clone_path,
                        check=True,
                        capture_output=True,
                        text=True,
                        timeout=15,
                        env=git_environment,
                    ).stdout.strip()
                    source_metadata = {
                        "repository": full_name,
                        "url": repository.get("html_url"),
                        "license_spdx_id": license_spdx,
                        "license_file": license_file,
                        "commit": revision,
                        "stars_at_discovery": repository.get("stargazers_count", 0),
                        "search_query": normalized_query,
                        "discovered_at_utc": datetime.now(timezone.utc).isoformat(),
                    }
                    (clone_path / ".training-source.json").write_text(
                        json.dumps(source_metadata, indent=2) + "\n",
                        encoding="utf-8",
                    )
                    shutil.move(str(clone_path), str(repository_path))

            seen_repositories.add(full_name)
            downloaded.append(source_metadata)
            accepted_for_query += 1
            print(
                "GitHub KiCad reference: "
                f"{full_name} ({license_spdx}, {source_metadata['commit']})"
            )
            if accepted_for_query >= max_repositories:
                break

        if accepted_for_query == 0:
            print(
                "No new qualifying GitHub KiCad projects found for "
                f"{normalized_query!r}; only small repositories with an "
                "allowlisted license and native KiCad files are accepted."
            )

    return downloaded


def fetch_references_main() -> None:
    repository_root = Path(__file__).parents[2]
    parser = argparse.ArgumentParser(
        description=(
            "Search GitHub for small, license-identified KiCad projects and "
            "download them before training."
        )
    )
    parser.add_argument(
        "--query",
        action="append",
        required=True,
        help="Search topic such as 'ESP32 Mini' (repeat to search multiple topics).",
    )
    parser.add_argument(
        "--max-repositories",
        type=int,
        default=3,
        help="Maximum qualifying projects to download per query (1-5).",
    )
    parser.add_argument(
        "--max-total-repositories",
        type=int,
        default=8,
        help="Absolute download limit across all supplied queries (1-20).",
    )
    parser.add_argument(
        "--destination",
        type=Path,
        default=repository_root / "training-data" / "public-kicad",
        help="Local directory for downloaded references.",
    )
    args = parser.parse_args()
    sources = download_github_reference_projects(
        args.query,
        args.destination,
        args.max_repositories,
        args.max_total_repositories,
    )
    if not sources:
        raise RuntimeError(
            "No new qualifying KiCad references were downloaded. Try a more "
            "specific query or inspect the existing reference directory."
        )
    print(json.dumps(sources, indent=2))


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


def split_training_documents(
    documents: list[tuple[str, str]], validation_fraction: float = 0.1
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    if not 0.05 <= validation_fraction <= 0.3:
        raise ValueError("validation_fraction must be between 0.05 and 0.3.")

    sources = sorted({source for source, _ in documents})
    if len(sources) < 2:
        raise ValueError(
            "At least two distinct source documents are required for held-out validation."
        )
    validation_source_count = min(
        len(sources) - 1,
        max(1, round(len(sources) * validation_fraction)),
    )
    validation_sources = set(
        sorted(
            sources,
            key=lambda source: hashlib.sha256(source.encode("utf-8")).hexdigest(),
        )[:validation_source_count]
    )
    training_documents = [
        document for document in documents if document[0] not in validation_sources
    ]
    validation_documents = [
        document for document in documents if document[0] in validation_sources
    ]
    return training_documents, validation_documents


def next_token_accuracy(predictions, labels) -> float:
    if len(predictions) != len(labels):
        raise ValueError("Prediction and label batch sizes do not match.")
    correct = 0
    total = 0
    for prediction_row, label_row in zip(predictions, labels):
        if len(prediction_row) != len(label_row):
            raise ValueError("Prediction and label sequence lengths do not match.")
        for prediction, expected in zip(prediction_row[:-1], label_row[1:]):
            expected_id = int(expected)
            if expected_id == -100:
                continue
            correct += int(int(prediction) == expected_id)
            total += 1
    if not total:
        raise ValueError("Validation labels contain no tokens for accuracy scoring.")
    return correct / total


def load_training_feedback(feedback_root: Path) -> list[tuple[str, str]]:
    supported_suffixes = {".md", ".txt", ".json", ".jsonl", ".rpt"}
    if not feedback_root.is_dir():
        return []
    records: list[tuple[str, str]] = []
    for path in _iter_project_files(feedback_root, "*"):
        if (
            not path.is_file()
            or path.suffix.lower() not in supported_suffixes
            or path.name.startswith(".")
        ):
            continue
        raw = path.read_text(encoding="utf-8", errors="replace")
        if path.suffix.lower() == ".jsonl":
            formatted_lines: list[str] = []
            for idx, line in enumerate(raw.splitlines(), start=1):
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    item = json.loads(stripped)
                except json.JSONDecodeError:
                    formatted_lines.append(stripped)
                    continue
                if isinstance(item, dict) and {"prompt", "chosen"}.issubset(item.keys()):
                    cat = item.get("category", f"pair_{idx}")
                    block = (
                        f"Verified EDA Example ({cat}):\n"
                        f"Prompt: {item['prompt']}\n"
                        f"Verified Solution: {item['chosen']}\n"
                    )
                    if item.get("rejected"):
                        block += f"Avoid (Rejected): {item['rejected']}\n"
                    formatted_lines.append(block)
                else:
                    formatted_lines.append(stripped)
            if formatted_lines:
                records.append((str(path), "\n".join(formatted_lines)))
        else:
            records.append((str(path), raw))
    return records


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


def extract_reference_schematic_doc(schematic_path: Path) -> tuple[str, str]:
    """Extract a compact engineering summary from one local KiCad schematic."""
    resolved = Path(schematic_path).expanduser()
    if not resolved.is_file():
        raise FileNotFoundError(f"Reference KiCad schematic was not found: {resolved}")
    if resolved.suffix.lower() != ".kicad_sch":
        raise ValueError(f"Reference schematic must be a .kicad_sch file: {resolved}")
    return (
        f"{resolved.parent.name}/{resolved.name}.summary",
        _summarize_kicad_schematic(resolved, resolved.parent.name),
    )


def _summarize_kicad_pcb_and_project(project_dir: Path) -> list[tuple[str, str]]:
    docs: list[tuple[str, str]] = []
    project_name = project_dir.name
    for pcb_path in _iter_project_files(project_dir, "*.kicad_pcb"):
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

    for pro_path in _iter_project_files(project_dir, "*.kicad_pro"):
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

    for readme_path in _iter_project_files(resolved, "README.md"):
        text = readme_path.read_text(encoding="utf-8", errors="replace").strip()
        if text:
            docs.append((f"{project_name}/{readme_path.name}", text[:8000]))

    for sch_path in _iter_project_files(resolved, "*.kicad_sch"):
        _, summary = extract_reference_schematic_doc(sch_path)
        docs.append((f"{project_name}/{sch_path.name}.summary", summary))

    docs.extend(_summarize_kicad_pcb_and_project(resolved))

    for report_path in _iter_project_files(resolved, "*.rpt"):
        text = report_path.read_text(encoding="utf-8", errors="replace").strip()
        if text:
            docs.append((f"{project_name}/{report_path.name}", text[:4000]))

    for csv_path in _iter_project_files(resolved, "*.csv"):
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
    feedback_root: Path | None = None,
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
        for candidate in (repo_root / "docs" / doc_name, repo_root / doc_name):
            if candidate.is_file():
                documents.append((str(candidate), candidate.read_text(encoding="utf-8")))
                break
    documents.extend(guides)
    documents.extend(_load_mcp_tool_docs())
    documents.append(("KiCad design workflow", _KICAD_WORKFLOW))
    feedback_directory = (
        feedback_root if feedback_root is not None else repo_root / "training-data" / "feedback"
    )
    documents.extend(load_training_feedback(feedback_directory))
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


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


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
            EarlyStoppingCallback,
            Trainer,
            TrainerCallback,
            TrainingArguments,
        )
    except ImportError as error:
        raise RuntimeError(
            "Training dependencies are missing. Install the 'training' extra and "
            "a CUDA-enabled PyTorch build."
        ) from error

    if not torch.cuda.is_available():
        raise RuntimeError(
            "CUDA is not available. This trainer requires an NVIDIA GPU and does "
            "not fall back to Intel integrated graphics or the CPU. Install a "
            "CUDA-enabled PyTorch build and verify the NVIDIA driver with nvidia-smi."
        )
    cuda_device_index = torch.cuda.current_device()
    torch.cuda.set_device(cuda_device_index)
    cuda_device_name = torch.cuda.get_device_name(cuda_device_index)
    print(
        f"Training device: NVIDIA CUDA GPU {cuda_device_name} "
        f"(cuda:{cuda_device_index})"
    )
    if args.sequence_length < 64 or args.sequence_length > 512:
        raise ValueError("sequence_length must be between 64 and 512 for this profile.")
    if not args.until_stopped and (args.max_steps is None or args.max_steps < 1):
        raise ValueError("max_steps must be at least 1 unless --until-stopped is set.")
    if args.until_stopped and args.max_steps is not None:
        raise ValueError("--max-steps cannot be used together with --until-stopped.")
    if not 1 <= args.batch_size <= 4:
        raise ValueError("batch_size must be between 1 and 4 for this profile.")
    if not 1 <= args.gradient_accumulation_steps <= 32:
        raise ValueError(
            "gradient_accumulation_steps must be between 1 and 32."
        )
    if args.eval_steps < 1:
        raise ValueError("eval_steps must be at least 1.")
    if not 1 <= args.early_stopping_patience <= 10:
        raise ValueError("early_stopping_patience must be between 1 and 10.")
    if not 0 < args.target_validation_accuracy <= 1:
        raise ValueError("target_validation_accuracy must be greater than 0 and at most 1.")
    if not 0 <= args.early_stopping_threshold < 1:
        raise ValueError("early_stopping_threshold must be between 0 and 1.")
    if not 0.05 <= args.validation_fraction <= 0.3:
        raise ValueError("validation_fraction must be between 0.05 and 0.3.")
    output_dir = Path(args.output).expanduser().resolve()
    if output_dir.exists() and any(output_dir.iterdir()):
        raise FileExistsError(
            f"Training output is not empty; use a new experiment directory: {output_dir}"
        )

    reference_projects = [
        Path(p).expanduser().resolve() for p in args.reference_project
    ]
    repository_root = Path(__file__).parents[2]
    public_reference_root = repository_root / "training-data" / "public-kicad"
    if args.github_reference_query and not args.auto_discover_github:
        raise ValueError(
            "--github-reference-query requires --auto-discover-github."
        )
    if args.auto_discover_github:
        github_queries = [
            *_DEFAULT_GITHUB_REFERENCE_QUERIES,
            *args.github_reference_query,
        ]
        print(
            "Searching GitHub for licensed KiCad project references before "
            "starting offline training."
        )
        download_github_reference_projects(
            github_queries,
            public_reference_root,
            args.github_max_repositories_per_topic,
            args.github_max_total_repositories,
        )
    reference_projects.extend(discover_kicad_projects(public_reference_root))
    reference_projects = list(dict.fromkeys(reference_projects))
    online_reference_sources = [
        json.loads(source_manifest_path.read_text(encoding="utf-8"))
        for source_manifest_path in _iter_project_files(
            public_reference_root, ".training-source.json"
        )
    ]
    reference_schematics = [
        Path(p).expanduser().resolve() for p in args.reference_schematic
    ]
    reference_docs = [
        doc for project_dir in reference_projects for doc in extract_reference_project_docs(project_dir)
    ]
    reference_docs.extend(
        extract_reference_schematic_doc(schematic_path)
        for schematic_path in reference_schematics
    )
    feedback_documents = load_training_feedback(args.feedback_root)
    source_documents, kicad_document_count = _load_training_documents(
        reference_projects,
        args.feedback_root,
    )
    source_documents.extend(
        extract_reference_schematic_doc(schematic_path)
        for schematic_path in reference_schematics
    )
    training_documents, validation_documents = split_training_documents(
        source_documents,
        args.validation_fraction,
    )
    training_texts = build_training_texts(training_documents, args.chunk_chars)
    validation_texts = build_training_texts(validation_documents, args.chunk_chars)
    training_dataset = Dataset.from_dict({"text": training_texts})
    validation_dataset = Dataset.from_dict({"text": validation_texts})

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

    def tokenize_and_group(dataset):
        tokenized_dataset = dataset.map(
            lambda batch: tokenizer(
                [text + tokenizer.eos_token for text in batch["text"]],
                truncation=False,
            ),
            batched=True,
            remove_columns=["text"],
        )
        return tokenized_dataset.map(group_texts, batched=True)

    tokenized_training = tokenize_and_group(training_dataset)
    tokenized_validation = tokenize_and_group(validation_dataset)
    if len(tokenized_training) == 0:
        raise RuntimeError(
            "The local documentation produced no training sequences at the "
            "selected sequence length."
        )
    if len(tokenized_validation) == 0:
        raise RuntimeError(
            "The held-out documents produced no validation sequences at the "
            "selected sequence length; add more source documents."
        )
    training_sequence_count = len(tokenized_training)
    validation_sequence_count = len(tokenized_validation)
    effective_batch_size = args.batch_size * args.gradient_accumulation_steps
    optimizer_steps_per_epoch = (
        training_sequence_count + effective_batch_size - 1
    ) // effective_batch_size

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
        device_map={"": cuda_device_index},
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

    output_dir.mkdir(parents=True, exist_ok=True)

    def preprocess_logits_for_metrics(logits, _labels):
        if isinstance(logits, tuple):
            logits = logits[0]
        return logits.argmax(dim=-1)

    def compute_metrics(evaluation):
        return {
            "token_accuracy": next_token_accuracy(
                evaluation.predictions,
                evaluation.label_ids,
            )
        }

    class StopAtTargetAccuracy(TrainerCallback):
        def __init__(self, target: float) -> None:
            self.target = target
            self.reached = False

        def on_evaluate(self, training_args, state, control, metrics=None, **kwargs):
            accuracy = (metrics or {}).get("eval_token_accuracy")
            if accuracy is not None and accuracy >= self.target:
                self.reached = True
                control.should_training_stop = True
                print(
                    f"Held-out next-token accuracy reached {accuracy:.1%}; "
                    "stopping at the configured target."
                )
            return control

    target_accuracy_callback = StopAtTargetAccuracy(
        args.target_validation_accuracy
    )
    effective_max_steps = -1 if args.until_stopped else (args.max_steps or 100)
    effective_eval_steps = (
        args.eval_steps
        if args.until_stopped
        else min(args.eval_steps, effective_max_steps)
    )
    training_arguments = {
        "output_dir": str(output_dir),
        "max_steps": effective_max_steps,
        "num_train_epochs": 1_000_000 if args.until_stopped else 3,
        "per_device_train_batch_size": args.batch_size,
        "gradient_accumulation_steps": args.gradient_accumulation_steps,
        "learning_rate": 2e-4,
        "fp16": True,
        "gradient_checkpointing": True,
        "gradient_checkpointing_kwargs": {"use_reentrant": False},
        "logging_steps": 5,
        "eval_steps": effective_eval_steps,
        "save_steps": effective_eval_steps,
        "save_total_limit": 2,
        "load_best_model_at_end": True,
        "metric_for_best_model": "eval_token_accuracy",
        "greater_is_better": True,
        "optim": "paged_adamw_8bit",
        "report_to": "none",
        "remove_unused_columns": False,
    }
    evaluation_strategy_argument = (
        "eval_strategy"
        if "eval_strategy" in inspect.signature(
            TrainingArguments.__init__
        ).parameters
        else "evaluation_strategy"
    )
    training_arguments[evaluation_strategy_argument] = "steps"
    callbacks = [target_accuracy_callback]
    if not args.until_stopped:
        callbacks.append(
            EarlyStoppingCallback(
                early_stopping_patience=args.early_stopping_patience,
                early_stopping_threshold=args.early_stopping_threshold,
            )
        )
    trainer = Trainer(
        model=model,
        args=TrainingArguments(**training_arguments),
        train_dataset=tokenized_training,
        eval_dataset=tokenized_validation,
        data_collator=DataCollatorForLanguageModeling(
            tokenizer=tokenizer,
            mlm=False,
        ),
        compute_metrics=compute_metrics,
        preprocess_logits_for_metrics=preprocess_logits_for_metrics,
        callbacks=callbacks,
    )
    training_started = time.monotonic()
    user_stopped_training = False
    training_result = None
    try:
        training_result = trainer.train()
    except KeyboardInterrupt:
        user_stopped_training = True
        trainer.save_state()
        print("Stop requested; evaluating and saving the current adapter.")
    training_runtime_seconds = time.monotonic() - training_started
    evaluation_metrics = trainer.evaluate()
    model.save_pretrained(output_dir)
    tokenizer.save_pretrained(output_dir)

    repository_root = Path(__file__).parents[2]
    revision = subprocess.run(
        ["git", "-C", str(repository_root), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    dirty_check = subprocess.run(
        ["git", "-C", str(repository_root), "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=False,
    )
    source_manifest = [
        {
            "source": source,
            "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
            "characters": len(content),
        }
        for source, content in source_documents
    ]
    base_model_manifest = [
        {
            "file": path.name,
            "size_bytes": path.stat().st_size,
            "sha256": _sha256_file(path),
        }
        for path in sorted(model_directory.iterdir())
        if path.is_file()
    ]
    adapter_manifest = [
        {
            "file": path.name,
            "size_bytes": path.stat().st_size,
            "sha256": _sha256_file(path),
        }
        for path in sorted(output_dir.iterdir())
        if path.is_file() and path.name != "training_manifest.json"
    ]
    if training_result is None:
        training_loss = next(
            (
                entry["loss"]
                for entry in reversed(trainer.state.log_history)
                if "loss" in entry
            ),
            None,
        )
        training_metrics = {}
    else:
        training_loss = training_result.training_loss
        training_metrics = training_result.metrics
    validation_loss = evaluation_metrics.get("eval_loss")
    validation_token_accuracy = evaluation_metrics.get("eval_token_accuracy")
    if target_accuracy_callback.reached:
        training_stop_reason = "target_validation_accuracy"
    elif user_stopped_training:
        training_stop_reason = "user_interrupt"
    elif (
        not args.until_stopped
        and trainer.state.global_step >= effective_max_steps
    ):
        training_stop_reason = "max_steps"
    else:
        training_stop_reason = "early_stopping_or_epoch_limit"
    manifest = {
        "base_model": str(model_directory),
        "base_model_files": base_model_manifest,
        "adapter_directory": str(output_dir),
        "adapter_files": adapter_manifest,
        "repository_revision": revision.stdout.strip() if revision.returncode == 0 else None,
        "repository_dirty": bool(dirty_check.stdout.strip()),
        "training_scope": (
            "local KiCad docs, KiCad MCP tool descriptions, and local reference projects/schematics"
            if reference_projects or reference_schematics
            else "local KiCad docs and KiCad MCP tool descriptions only"
        ),
        "installed_kicad_document_count": kicad_document_count,
        "mcp_tool_count": len(_load_mcp_tool_docs()),
        "reference_projects": [str(path) for path in reference_projects],
        "reference_schematics": [str(path) for path in reference_schematics],
        "online_reference_sources": online_reference_sources,
        "auto_discover_github": args.auto_discover_github,
        "github_reference_queries": (
            [
                *_DEFAULT_GITHUB_REFERENCE_QUERIES,
                *args.github_reference_query,
            ]
            if args.auto_discover_github
            else []
        ),
        "reference_document_count": len(reference_docs),
        "source_documents": source_manifest,
        "feedback_document_count": len(feedback_documents),
        "training_text_count": len(training_texts),
        "validation_text_count": len(validation_texts),
        "training_sequence_count": training_sequence_count,
        "validation_sequence_count": validation_sequence_count,
        "optimizer_steps_per_epoch": optimizer_steps_per_epoch,
        "training_dataset_sha256": hashlib.sha256(
            (
                "\n".join(training_texts)
                + "\n---HELD-OUT-VALIDATION---\n"
                + "\n".join(validation_texts)
            ).encode("utf-8")
        ).hexdigest(),
        "sequence_length": args.sequence_length,
        "per_device_train_batch_size": args.batch_size,
        "gradient_accumulation_steps": args.gradient_accumulation_steps,
        "effective_batch_size": effective_batch_size,
        "learning_rate": 2e-4,
        "max_steps": None if args.until_stopped else effective_max_steps,
        "until_stopped": args.until_stopped,
        "training_steps_completed": trainer.state.global_step,
        "training_stopped_by_user": user_stopped_training,
        "training_stop_reason": training_stop_reason,
        "early_stopping_patience": (
            None if args.until_stopped else args.early_stopping_patience
        ),
        "target_validation_accuracy": args.target_validation_accuracy,
        "target_validation_accuracy_reached": (
            validation_token_accuracy is not None
            and validation_token_accuracy >= args.target_validation_accuracy
        ),
        "training_loss": training_loss,
        "training_runtime_seconds": training_metrics.get(
            "train_runtime", training_runtime_seconds
        ),
        "validation_loss": validation_loss,
        "validation_token_accuracy": validation_token_accuracy,
        "validation_metric_note": (
            "Exact next-token accuracy on held-out source documents; it is not "
            "electrical correctness or design task accuracy."
        ),
        "eval_steps": effective_eval_steps,
        "cuda_device": cuda_device_name,
        "cuda_device_index": cuda_device_index,
        "retrieval_recommended": True,
    }
    (output_dir / "training_manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(manifest, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="CUDA LoRA fine-tuning from local KiCad documentation."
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
    parser.add_argument(
        "--reference-schematic",
        action="append",
        type=Path,
        default=[],
        help="Optional local .kicad_sch file to include without reading its project files.",
    )
    parser.add_argument(
        "--auto-discover-github",
        action="store_true",
        help=(
            "Search and download licensed GitHub KiCad projects before training; "
            "without this flag, training makes no network requests."
        ),
    )
    parser.add_argument(
        "--github-reference-query",
        action="append",
        default=[],
        help="Add a project-family search topic when --auto-discover-github is enabled.",
    )
    parser.add_argument(
        "--github-max-repositories-per-topic",
        type=int,
        default=1,
        help="Maximum qualifying GitHub projects per topic during auto discovery (1-5).",
    )
    parser.add_argument(
        "--github-max-total-repositories",
        type=int,
        default=6,
        help="Absolute download limit across automatic searches (1-20).",
    )
    parser.add_argument(
        "--feedback-root",
        type=Path,
        default=Path(__file__).parents[2] / "training-data" / "feedback",
        help="Local verified mistake/correction records to include in training.",
    )
    parser.add_argument("--max-steps", type=int)
    parser.add_argument(
        "--until-stopped",
        action="store_true",
        help="Train continuously until Ctrl+C or the target validation accuracy is reached.",
    )
    parser.add_argument("--sequence-length", type=int, default=256)
    parser.add_argument("--chunk-chars", type=int, default=1200)
    parser.add_argument("--eval-steps", type=int, default=25)
    parser.add_argument("--validation-fraction", type=float, default=0.1)
    parser.add_argument("--early-stopping-patience", type=int, default=3)
    parser.add_argument("--early-stopping-threshold", type=float, default=0.001)
    parser.add_argument(
        "--target-validation-accuracy",
        type=float,
        default=0.8,
        help=(
            "Stop once held-out next-token accuracy reaches this fraction; "
            "this is not electrical design accuracy."
        ),
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=2,
        help="Per-device micro-batch size; keep small on GPUs with 4 GB VRAM.",
    )
    parser.add_argument(
        "--gradient-accumulation-steps",
        type=int,
        default=4,
        help="Gradient accumulation steps; increases effective batch without raising VRAM much.",
    )
    _train(parser.parse_args())


if __name__ == "__main__":
    main()
