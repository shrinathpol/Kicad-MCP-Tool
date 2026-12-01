import json
import sys

import pcbnew


def main() -> None:
    request = json.load(sys.stdin)
    if request["operation"] != "place_footprint":
        raise ValueError(f"Unsupported pcbnew operation: {request['operation']}")

    board_path = request["board_path"]
    board = pcbnew.LoadBoard(board_path)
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
