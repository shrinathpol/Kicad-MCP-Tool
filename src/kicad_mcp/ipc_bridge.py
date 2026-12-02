from __future__ import annotations

from contextlib import contextmanager
import os
import threading
import time
from typing import Any, Callable, Iterator, TypeVar

T = TypeVar("T")

_AS_BUSY_CODE = 7
_AS_NOT_READY_CODE = 4

try:
    import kipy
    from kipy import board_types as kipy_board_types
    from kipy import errors as kipy_errors
    from kipy import geometry as kipy_geometry

    KIPY_AVAILABLE = True
    _AS_BUSY_CODE = int(getattr(kipy_errors.ApiStatusCode, "AS_BUSY", 7))
    _AS_NOT_READY_CODE = int(getattr(kipy_errors.ApiStatusCode, "AS_NOT_READY", 4))
except ImportError:  # pragma: no cover - exercised when kipy is absent
    kipy = None  # type: ignore[assignment]
    kipy_board_types = None  # type: ignore[assignment]
    kipy_errors = None  # type: ignore[assignment]
    kipy_geometry = None  # type: ignore[assignment]
    KIPY_AVAILABLE = False

_RETRYABLE_STATUS_CODES: frozenset[int] = frozenset({_AS_BUSY_CODE, _AS_NOT_READY_CODE})


def _is_retryable_api_error(exc: Exception) -> bool:
    code = getattr(exc, "code", None)
    if code is not None and int(code) in _RETRYABLE_STATUS_CODES:
        return True
    text = str(exc).upper()
    return "AS_BUSY" in text or "AS_NOT_READY" in text


def call_with_busy_retry(
    func: Callable[[], T],
    *,
    max_retries: int = 5,
    base_delay_s: float = 0.15,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> T:
    """Execute a KiCad IPC call with exponential backoff on AS_BUSY / AS_NOT_READY."""
    if max_retries < 1:
        raise ValueError("max_retries must be at least 1.")
    attempt = 0
    while True:
        try:
            return func()
        except Exception as exc:
            attempt += 1
            if attempt >= max_retries or not _is_retryable_api_error(exc):
                raise
            sleep_fn(base_delay_s * (2 ** (attempt - 1)))


@contextmanager
def atomic_board_commit(
    board: Any,
    message: str = "KiCad MCP edit",
    *,
    max_retries: int = 5,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> Iterator[Any]:
    """Wrap live board mutations in a single KiCad Undo transaction."""
    commit = call_with_busy_retry(
        board.begin_commit,
        max_retries=max_retries,
        sleep_fn=sleep_fn,
    )
    try:
        yield board
    except Exception:
        try:
            board.drop_commit(commit)
        except Exception:
            pass
        raise
    else:
        call_with_busy_retry(
            lambda: board.push_commit(commit, message=message),
            max_retries=max_retries,
            sleep_fn=sleep_fn,
        )


def _nm_to_mm(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return round(float(value) / 1_000_000.0, 4)
    except (TypeError, ValueError):
        return None


def _extract_text_field(field_obj: Any) -> str:
    if field_obj is None:
        return ""
    text_obj = getattr(field_obj, "text", None)
    if text_obj is not None:
        val = getattr(text_obj, "value", None)
        if val is not None:
            return str(val).strip()
    val = getattr(field_obj, "value", None)
    if val is not None:
        return str(val).strip()
    return ""


def _extract_net_name(item: Any) -> str:
    net = getattr(item, "net", None)
    if net is None:
        return ""
    name = getattr(net, "name", None)
    return str(name).strip() if name else ""


def _summarize_selection_items(
    items: list[Any],
    board_name: str = "",
) -> dict[str, Any]:
    footprints: list[dict[str, Any]] = []
    nets: set[str] = set()
    track_count = 0
    via_count = 0
    zone_count = 0
    pad_count = 0
    other_count = 0

    for item in items:
        cls_name = type(item).__name__
        net_name = _extract_net_name(item)
        if net_name:
            nets.add(net_name)

        if cls_name == "FootprintInstance" or hasattr(item, "reference_field"):
            pos = getattr(item, "position", None)
            orient = getattr(item, "orientation", None)
            footprints.append(
                {
                    "reference": _extract_text_field(getattr(item, "reference_field", None)),
                    "value": _extract_text_field(getattr(item, "value_field", None)),
                    "x_mm": _nm_to_mm(getattr(pos, "x", None)) if pos is not None else None,
                    "y_mm": _nm_to_mm(getattr(pos, "y", None)) if pos is not None else None,
                    "rotation_deg": (
                        round(float(getattr(orient, "degrees", 0.0)), 2)
                        if orient is not None and hasattr(orient, "degrees")
                        else None
                    ),
                }
            )
        elif "Track" in cls_name or "ArcTrack" in cls_name:
            track_count += 1
        elif "Via" in cls_name:
            via_count += 1
        elif "Zone" in cls_name:
            zone_count += 1
        elif "Pad" in cls_name:
            pad_count += 1
        else:
            other_count += 1

    return {
        "connected": True,
        "board_name": board_name,
        "total_selected": len(items),
        "footprints": footprints,
        "nets": sorted(nets),
        "track_count": track_count,
        "via_count": via_count,
        "zone_count": zone_count,
        "pad_count": pad_count,
        "other_count": other_count,
    }


def format_live_selection_context(selection: dict[str, Any] | None) -> str:
    """Format a compact prompt prefix describing the user's live KiCad 10 selection."""
    if not selection or not selection.get("connected"):
        return ""
    total = int(selection.get("total_selected") or 0)
    if total <= 0:
        return ""

    parts: list[str] = []
    footprints = selection.get("footprints") or []
    if footprints:
        fp_labels = [
            f"{fp['reference']} ({fp['value']})" if fp.get("value") else fp["reference"]
            for fp in footprints[:8]
            if fp.get("reference")
        ]
        if fp_labels:
            suffix = f" (+{len(footprints) - 8} more)" if len(footprints) > 8 else ""
            parts.append("footprints=" + ", ".join(fp_labels) + suffix)

    nets = selection.get("nets") or []
    if nets:
        net_preview = ", ".join(str(n) for n in nets[:8])
        suffix = f" (+{len(nets) - 8} more)" if len(nets) > 8 else ""
        parts.append(f"nets={net_preview}{suffix}")

    counts: list[str] = []
    for key, label in (
        ("track_count", "tracks"),
        ("via_count", "vias"),
        ("zone_count", "zones"),
        ("pad_count", "pads"),
    ):
        val = int(selection.get(key) or 0)
        if val > 0:
            counts.append(f"{val} {label}")
    if counts:
        parts.append("items=" + ", ".join(counts))

    if not parts:
        return ""
    board_name = str(selection.get("board_name") or "").strip()
    header = f"Live KiCad Selection ({board_name})" if board_name else "Live KiCad Selection"
    return f"[{header}: {'; '.join(parts)}]"


class KiCadIPCClient:
    """Thread-safe singleton wrapper around KiCad 10's official kipy IPC API."""

    def __init__(
        self,
        socket_path: str | None = None,
        client_name: str = "kicad-mcp",
        timeout_ms: int = 1500,
    ) -> None:
        self._socket_path = socket_path or os.environ.get("KICAD_API_SOCKET") or None
        self._client_name = client_name
        self._timeout_ms = timeout_ms
        self._lock = threading.RLock()
        self._client: Any = None

    def reset(self) -> None:
        with self._lock:
            self._client = None

    def _connect_locked(self, timeout_ms: int | None = None) -> Any:
        if not KIPY_AVAILABLE or kipy is None:
            raise RuntimeError(
                "kicad-python (kipy) is not installed. Run 'pip install kicad-python'."
            )
        if self._client is not None:
            try:
                self._client.ping()
                return self._client
            except Exception:
                self._client = None

        self._client = kipy.KiCad(
            socket_path=self._socket_path,
            client_name=self._client_name,
            timeout_ms=timeout_ms or self._timeout_ms,
        )
        self._client.ping()
        return self._client

    def get_status(self, timeout_ms: int = 1000) -> dict[str, Any]:
        if not KIPY_AVAILABLE:
            return {
                "kipy_installed": False,
                "connected": False,
                "backend_mode": "headless_file_fallback",
                "detail": "kicad-python (kipy) is not installed.",
            }
        with self._lock:
            try:
                client = self._connect_locked(timeout_ms=timeout_ms)
                version = str(call_with_busy_retry(client.get_version))
                api_version = str(client.get_api_version())
                open_board = ""
                try:
                    board = call_with_busy_retry(client.get_board)
                    open_board = str(getattr(board, "name", "") or "")
                except Exception:
                    open_board = ""
                return {
                    "kipy_installed": True,
                    "connected": True,
                    "backend_mode": "live_ipc",
                    "kicad_version": version,
                    "api_version": api_version,
                    "open_board": open_board,
                    "socket_path": self._socket_path or "default",
                }
            except Exception as exc:
                self._client = None
                return {
                    "kipy_installed": True,
                    "connected": False,
                    "backend_mode": "headless_file_fallback",
                    "detail": str(exc),
                    "hint": (
                        "Open KiCad 10 PCB Editor and enable "
                        "'Preferences -> Plugins -> Enable KiCad API' for live IPC editing. "
                        "Headless file/CLI tools remain fully functional."
                    ),
                }

    def get_live_selection(self, timeout_ms: int = 1000) -> dict[str, Any]:
        if not KIPY_AVAILABLE:
            return {"connected": False, "total_selected": 0, "footprints": [], "nets": []}
        with self._lock:
            try:
                client = self._connect_locked(timeout_ms=timeout_ms)
                board = call_with_busy_retry(client.get_board)
                items = list(call_with_busy_retry(board.get_selection))
                board_name = str(getattr(board, "name", "") or "")
                return _summarize_selection_items(items, board_name=board_name)
            except Exception as exc:
                self._client = None
                return {
                    "connected": False,
                    "total_selected": 0,
                    "footprints": [],
                    "nets": [],
                    "error": str(exc),
                }

    def get_live_board_summary(self, timeout_ms: int = 1500) -> dict[str, Any]:
        with self._lock:
            client = self._connect_locked(timeout_ms=timeout_ms)
            board = call_with_busy_retry(client.get_board)
            board_name = str(getattr(board, "name", "") or "")
            footprints = list(call_with_busy_retry(board.get_footprints))
            tracks = list(call_with_busy_retry(board.get_tracks))
            vias = list(call_with_busy_retry(board.get_vias))
            zones = list(call_with_busy_retry(board.get_zones))
            nets = list(call_with_busy_retry(board.get_nets))
            selection = list(call_with_busy_retry(board.get_selection))

            copper_layers = None
            try:
                copper_layers = int(call_with_busy_retry(board.get_copper_layer_count))
            except Exception:
                pass

            stackup_layers: list[dict[str, Any]] = []
            try:
                stackup = call_with_busy_retry(board.get_stackup)
                for layer in getattr(stackup, "layers", []) or []:
                    stackup_layers.append(
                        {
                            "name": str(getattr(layer, "user_name", "") or getattr(layer, "layer", "")),
                            "thickness_mm": _nm_to_mm(getattr(layer, "thickness", None)),
                            "material": str(getattr(layer, "material_name", "") or ""),
                        }
                    )
            except Exception:
                pass

            return {
                "connected": True,
                "backend_mode": "live_ipc",
                "board_name": board_name,
                "copper_layers": copper_layers,
                "footprint_count": len(footprints),
                "track_count": len(tracks),
                "via_count": len(vias),
                "zone_count": len(zones),
                "net_count": len(nets),
                "stackup_layers": stackup_layers,
                "selection": _summarize_selection_items(selection, board_name=board_name),
            }

    def refill_live_zones(self, block: bool = True, timeout_ms: int = 2000) -> dict[str, Any]:
        with self._lock:
            client = self._connect_locked(timeout_ms=timeout_ms)
            board = call_with_busy_retry(client.get_board)
            call_with_busy_retry(lambda: board.refill_zones(block=block))
            return {
                "connected": True,
                "backend_mode": "live_ipc",
                "board_name": str(getattr(board, "name", "") or ""),
                "zones_refilled": True,
                "blocked_until_complete": block,
            }

    def move_footprint_live(
        self,
        reference: str,
        x_mm: float,
        y_mm: float,
        rotation_degrees: float | None = None,
        commit_message: str | None = None,
    ) -> dict[str, Any]:
        if not KIPY_AVAILABLE or kipy_geometry is None:
            raise RuntimeError("kicad-python (kipy) is not installed.")
        with self._lock:
            client = self._connect_locked()
            board = call_with_busy_retry(client.get_board)
            footprints = list(call_with_busy_retry(board.get_footprints))
            target = None
            for fp in footprints:
                if _extract_text_field(getattr(fp, "reference_field", None)) == reference:
                    target = fp
                    break
            if target is None:
                raise LookupError(f"Footprint '{reference}' not found on live board.")

            msg = commit_message or f"KiCad MCP: move {reference} to ({x_mm:.2f}, {y_mm:.2f}) mm"
            with atomic_board_commit(board, message=msg):
                target.position = kipy_geometry.Vector2.from_xy(
                    kipy_geometry.from_mm(float(x_mm)),
                    kipy_geometry.from_mm(float(y_mm)),
                )
                if rotation_degrees is not None:
                    target.orientation = kipy_geometry.Angle.from_degrees(float(rotation_degrees))
                call_with_busy_retry(lambda: board.update_items([target]))

            return {
                "connected": True,
                "backend_mode": "live_ipc",
                "board_name": str(getattr(board, "name", "") or ""),
                "reference": reference,
                "x_mm": float(x_mm),
                "y_mm": float(y_mm),
                "rotation_degrees": rotation_degrees,
                "undo_commit_message": msg,
            }


_SINGLETON_IPC = KiCadIPCClient()


def get_ipc_client() -> KiCadIPCClient:
    """Return the process-wide singleton KiCad 10 IPC client."""
    return _SINGLETON_IPC
