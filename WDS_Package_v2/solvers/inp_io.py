"""Native EPANET 2.2 .inp parser and writer."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def parse_epanet_inp(inp_path: Path) -> Dict[str, Any]:
    """Parse any EPANET 2.2 .inp file into structured dictionaries."""
    model: Dict[str, Any] = {
        "title": "",
        "junctions": {},
        "reservoirs": {},
        "tanks": {},
        "pipes": {},
        "pumps": {},
        "valves": {},
        "curves": {},
        "controls": [],
        "patterns": {},
        "status": {},
        "times": {"DURATION": "0:00", "HYDRAULIC TIMESTEP": "1:00", "REPORT TIMESTEP": "1:00"},
        "options": {
            "UNITS": "LPS",
            "HEADLOSS": "H-W",
            "SPECIFIC GRAVITY": "1.0",
            "VISCOSITY": "1.0",
            "TRIALS": "100",
            "ACCURACY": "0.001",
            "UNBALANCED": "Continue 10",
        },
        "coordinates": {},
        "vertices": {},
    }

    section: Optional[str] = None
    for raw in inp_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.split(";")[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip().upper()
            continue
        parts = line.split()
        if section == "TITLE":
            model["title"] += (line + " ")
        elif section == "JUNCTIONS" and len(parts) >= 2:
            model["junctions"][parts[0]] = {
                "elev": float(parts[1]),
                "demand": float(parts[2]) if len(parts) > 2 else 0.0,
                "pattern": parts[3] if len(parts) > 3 else "",
            }
        elif section == "RESERVOIRS" and len(parts) >= 2:
            model["reservoirs"][parts[0]] = {
                "head": float(parts[1]),
                "pattern": parts[2] if len(parts) > 2 else "",
            }
        elif section == "TANKS" and len(parts) >= 6:
            model["tanks"][parts[0]] = {
                "elev": float(parts[1]),
                "init_level": float(parts[2]),
                "min_level": float(parts[3]),
                "max_level": float(parts[4]),
                "diameter": float(parts[5]),
                "min_vol": float(parts[6]) if len(parts) > 6 else 0.0,
            }
        elif section == "PIPES" and len(parts) >= 6:
            model["pipes"][parts[0]] = {
                "node1": parts[1],
                "node2": parts[2],
                "length": float(parts[3]),
                "diameter": float(parts[4]),
                "roughness": float(parts[5]),
                "minor_loss": float(parts[6]) if len(parts) > 6 else 0.0,
                "status": parts[7] if len(parts) > 7 else "Open",
            }
        elif section == "VALVES" and len(parts) >= 6:
            model["valves"][parts[0]] = {
                "node1": parts[1],
                "node2": parts[2],
                "diameter": float(parts[3]),
                "type": parts[4],
                "setting": float(parts[5]),
                "minor_loss": float(parts[6]) if len(parts) > 6 else 0.0,
            }
        elif section == "PUMPS" and len(parts) >= 4:
            model["pumps"][parts[0]] = {
                "node1": parts[1],
                "node2": parts[2],
                "params": " ".join(parts[3:]),
            }
        elif section == "CURVES" and len(parts) >= 3:
            model["curves"].setdefault(parts[0], []).append((float(parts[1]), float(parts[2])))
        elif section == "CONTROLS":
            model["controls"].append(line)
        elif section == "STATUS" and len(parts) >= 2:
            model["status"][parts[0]] = " ".join(parts[1:])
        elif section == "COORDINATES" and len(parts) >= 3:
            model["coordinates"][parts[0]] = (float(parts[1]), float(parts[2]))
        elif section == "VERTICES" and len(parts) >= 3:
            model["vertices"].setdefault(parts[0], []).append((float(parts[1]), float(parts[2])))

    model["title"] = model["title"].strip()
    return model


def write_epanet_inp(model: Dict[str, Any], inp_path: Path) -> None:
    """Write structured model dictionary to an EPANET 2.2 .inp file."""
    lines: List[str] = ["[TITLE]", model.get("title", "WDS Hydraulic Model"), ""]

    lines += ["[JUNCTIONS]", ";ID               Elev        Demand      Pattern"]
    for jid, j in model["junctions"].items():
        lines.append(f"{jid:<17} {j['elev']:<11.2f} {j['demand']:<11.4f} {j.get('pattern', '')}")

    lines += ["", "[RESERVOIRS]", ";ID               Head        Pattern"]
    for rid, r in model["reservoirs"].items():
        lines.append(f"{rid:<17} {r['head']:<11.2f} {r.get('pattern', '')}")

    if model.get("tanks"):
        lines += ["", "[TANKS]", ";ID               Elevation   InitLevel   MinLevel    MaxLevel    Diameter    MinVol"]
        for tid, t in model["tanks"].items():
            lines.append(
                f"{tid:<17} {t['elev']:<11.2f} {t['init_level']:<11.3f} {t['min_level']:<11.2f} "
                f"{t['max_level']:<11.2f} {t['diameter']:<11.2f} {t.get('min_vol', 0.0):<11.2f}"
            )

    lines += ["", "[PIPES]", ";ID               Node1             Node2             Length      Diameter    Roughness   MinorLoss   Status"]
    for pid, p in model["pipes"].items():
        lines.append(
            f"{pid:<17} {p['node1']:<17} {p['node2']:<17} {p['length']:<11.2f} "
            f"{p['diameter']:<11.1f} {p['roughness']:<11.2f} {p['minor_loss']:<11.2f} {p['status']}"
        )

    if model.get("pumps"):
        lines += ["", "[PUMPS]", ";ID               Node1             Node2             Parameters"]
        for pmp_id, pmp in model["pumps"].items():
            lines.append(f"{pmp_id:<17} {pmp['node1']:<17} {pmp['node2']:<17} {pmp['params']}")

    if model.get("valves"):
        lines += ["", "[VALVES]", ";ID               Node1             Node2             Diameter    Type    Setting     MinorLoss"]
        for vid, v in model["valves"].items():
            lines.append(
                f"{vid:<17} {v['node1']:<17} {v['node2']:<17} {v['diameter']:<11.1f} "
                f"{v['type']:<7} {v['setting']:<11.2f} {v.get('minor_loss', 0.0)}"
            )

    if model.get("curves"):
        lines += ["", "[CURVES]", ";ID               X-Value           Y-Value"]
        for cid, pts in model["curves"].items():
            for xv, yv in pts:
                lines.append(f"{cid:<17} {xv:<17.4f} {yv:<17.4f}")

    if model.get("controls"):
        lines += ["", "[CONTROLS]"]
        lines.extend(model["controls"])

    status_sec = model.get("status")
    if status_sec:
        lines += ["", "[STATUS]", ";ID               Status/Setting"]
        if isinstance(status_sec, dict):
            for lid, st_val in status_sec.items():
                lines.append(f"{lid:<17} {st_val}")
        elif isinstance(status_sec, list):
            lines.extend(str(item) for item in status_sec)

    if model.get("patterns"):
        lines += ["", "[PATTERNS]", ";ID               Multipliers"]
        for pat_id, mults in model["patterns"].items():
            for idx in range(0, len(mults), 6):
                chunk = "  ".join(f"{m:.3f}" for m in mults[idx:idx + 6])
                lines.append(f"{pat_id:<17} {chunk}")

    if model.get("times"):
        lines += ["", "[TIMES]"]
        for k, v in model["times"].items():
            lines.append(f" {k:<19} {v}")

    lines += ["", "[OPTIONS]"]
    for k, v in model["options"].items():
        lines.append(f" {k:<19} {v}")

    lines += ["", "[REPORT]", " STATUS             Yes", " SUMMARY            Yes", " NODES              All", " LINKS              All"]

    lines += ["", "[COORDINATES]", ";Node             X-Coord           Y-Coord"]
    for nid, (x, y) in model["coordinates"].items():
        lines.append(f"{nid:<17} {x:<17.2f} {y:<17.2f}")

    if model.get("vertices"):
        lines += ["", "[VERTICES]", ";Link             X-Coord           Y-Coord"]
        for lid, pts in model["vertices"].items():
            for (x, y) in pts:
                lines.append(f"{lid:<17} {x:<17.2f} {y:<17.2f}")

    lines += ["", "[END]"]
    inp_path.write_text("\n".join(lines), encoding="utf-8")


def parse_epanet_rpt(rpt_path: Path) -> Dict[str, Any]:
    """Parse EPANET 2.2 .rpt file directly for warnings, nodes, links, and EPS series."""
    text = rpt_path.read_text(encoding="utf-8", errors="ignore")
    warnings = [
        line.strip()
        for line in text.splitlines()
        if ("WARNING" in line.upper() or "ERROR" in line.upper())
        and not line.strip().startswith("Status")
    ]

    node_blocks: List[Tuple[str, Dict[str, Dict[str, Any]]]] = []
    link_blocks: List[Tuple[str, Dict[str, Dict[str, Any]]]] = []

    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        m_node = re.search(r"Node Results(?:\s+at\s+(\S+)\s+hrs)?", line)
        if m_node:
            t_label = m_node.group(1) or "0:00"
            nodes_dict: Dict[str, Dict[str, Any]] = {}
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("---"):
                i += 1
            i += 1
            while i < len(lines) and lines[i].strip():
                parts = lines[i].split()
                if len(parts) >= 4:
                    nid = parts[0]
                    try:
                        nodes_dict[nid] = {
                            "demand_lps": float(parts[1]),
                            "head_m": float(parts[2]),
                            "pressure_m": float(parts[3]),
                            "type": parts[4] if len(parts) > 4 else "Junction",
                        }
                    except ValueError:
                        pass
                i += 1
            node_blocks.append((t_label, nodes_dict))
            continue

        m_link = re.search(r"Link Results(?:\s+at\s+(\S+)\s+hrs)?", line)
        if m_link:
            t_label = m_link.group(1) or "0:00"
            links_dict: Dict[str, Dict[str, Any]] = {}
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("---"):
                i += 1
            i += 1
            while i < len(lines) and lines[i].strip():
                parts = lines[i].split()
                if len(parts) >= 4:
                    lid = parts[0]
                    try:
                        links_dict[lid] = {
                            "flow_lps": float(parts[1]),
                            "velocity_mps": float(parts[2]),
                            "headloss_m_per_km": float(parts[3]),
                            "status": parts[4] if len(parts) > 4 else "",
                        }
                    except ValueError:
                        pass
                i += 1
            link_blocks.append((t_label, links_dict))
            continue
        i += 1

    return {"warnings": warnings, "node_blocks": node_blocks, "link_blocks": link_blocks}
