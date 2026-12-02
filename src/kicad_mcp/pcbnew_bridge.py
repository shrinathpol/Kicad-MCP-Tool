import json
import math
import sys

import pcbnew


def _fit_board_outline(board: pcbnew.BOARD, margin_mm: float) -> dict[str, object]:
    if not math.isfinite(margin_mm) or not 0 < margin_mm <= 50:
        raise ValueError("margin_mm must be greater than 0 and no more than 50 mm.")
    footprints = list(board.GetFootprints())
    if not footprints:
        raise ValueError("Place at least one footprint before auto-sizing the outline.")

    edge_drawings = [
        drawing
        for drawing in board.GetDrawings()
        if drawing.GetLayer() == pcbnew.Edge_Cuts
    ]
    if (
        len(edge_drawings) != 1
        or not isinstance(edge_drawings[0], pcbnew.PCB_SHAPE)
        or edge_drawings[0].GetShape() != pcbnew.SHAPE_T_RECT
    ):
        raise ValueError(
            "Auto-sizing requires the single rectangular Edge.Cuts outline "
            "created by this tool; custom outlines are left unchanged."
        )

    boxes = [footprint.GetBoundingBox() for footprint in footprints]
    left = min(pcbnew.ToMM(box.GetLeft()) for box in boxes)
    top = min(pcbnew.ToMM(box.GetTop()) for box in boxes)
    right = max(pcbnew.ToMM(box.GetRight()) for box in boxes)
    bottom = max(pcbnew.ToMM(box.GetBottom()) for box in boxes)
    content_width = right - left
    content_height = bottom - top
    width = max(20.0, content_width + 2 * margin_mm)
    height = max(20.0, content_height + 2 * margin_mm)
    if width > 500 or height > 500:
        raise ValueError("Auto-sized board dimensions must not exceed 500 mm.")

    center_x = (left + right) / 2
    center_y = (top + bottom) / 2
    start = pcbnew.VECTOR2I(
        pcbnew.FromMM(center_x - width / 2),
        pcbnew.FromMM(center_y - height / 2),
    )
    end = pcbnew.VECTOR2I(
        pcbnew.FromMM(center_x + width / 2),
        pcbnew.FromMM(center_y + height / 2),
    )
    outline = edge_drawings[0]
    outline.SetStart(start)
    outline.SetEnd(end)
    return {
        "width_mm": width,
        "height_mm": height,
        "margin_mm": margin_mm,
        "footprint_count": len(footprints),
        "note": (
            "Outline is a preliminary footprint-bounds fit. Confirm enclosure, "
            "connectors, mounting holes, copper-edge rules, and manufacturer "
            "constraints before fabrication."
        ),
    }


def main() -> None:
    request = json.load(sys.stdin)
    operation = request["operation"]
    if operation not in {"place_footprint", "auto_size_board_outline"}:
        raise ValueError(f"Unsupported pcbnew operation: {request['operation']}")

    board_path = request["board_path"]
    board = pcbnew.LoadBoard(board_path)
    if operation == "auto_size_board_outline":
        result = _fit_board_outline(board, request["margin_mm"])
        pcbnew.SaveBoard(board_path, board)
        result["board_file"] = board_path
        print(json.dumps(result))
        return

    footprint = pcbnew.FootprintLoad(
        request["library_path"], request["footprint_name"]
    )
    if footprint is None:
        raise FileNotFoundError(
            f"Footprint not found: {request['library_path']}/"
            f"{request['footprint_name']}"
        )
    footprint.SetFPIDAsString(request["footprint_id"])
    reference = request["reference"]
    if any(item.GetReference() == reference for item in board.GetFootprints()):
        raise ValueError(f"Footprint reference {reference} already exists on the PCB.")

    footprint.SetReference(reference)
    footprint.SetValue(request["value"])
    footprint.SetPosition(
        pcbnew.VECTOR2I(
            pcbnew.FromMM(request["x_mm"]),
            pcbnew.FromMM(request["y_mm"]),
        )
    )
    footprint.SetOrientationDegrees(request["rotation_degrees"])
    net_assignments = request["net_assignments"]
    nets = {}
    for net_name in net_assignments.values():
        if net_name in nets:
            continue
        net = board.FindNet(net_name)
        if net is None:
            net = pcbnew.NETINFO_ITEM(board, net_name)
            board.Add(net)
        nets[net_name] = net

    board.Add(footprint)
    for pad in footprint.Pads():
        net = nets.get(net_assignments.get(pad.GetNumber()))
        if net is not None:
            pad.SetNet(net)

    pcbnew.SaveBoard(board_path, board)
    print(
        json.dumps(
            {
                "reference": reference,
                "footprint_id": request["footprint_id"],
                "board_file": board_path,
                "note": "Schematic pad nets were assigned; copper routing is still required.",
            }
        )
    )


if __name__ == "__main__":
    main()
