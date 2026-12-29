"""Writes a binary glTF file (.glb): one mesh, one primitive per material, positions only."""

import json
import struct
from array import array
from pathlib import Path


def write_glb(path: Path, positions: list, primitives: dict, name: str = "collision") -> None:
    pos = array("f", (c for p in positions for c in p))
    blocks = [pos.tobytes()]
    views = [{"buffer": 0, "byteOffset": 0, "byteLength": len(blocks[0]), "target": 34962}]
    # min / max read back as float32: the values really written
    axes = [pos[i::3] for i in range(3)]
    accessors = [
        {
            "bufferView": 0,
            "componentType": 5126,
            "count": len(positions),
            "type": "VEC3",
            "min": [min(a) for a in axes],
            "max": [max(a) for a in axes],
        }
    ]
    prims, materials, offset = [], [], len(blocks[0])
    for material, triangles in primitives.items():
        data = struct.pack(f"<{3 * len(triangles)}I", *(i for t in triangles for i in t))
        views.append({"buffer": 0, "byteOffset": offset, "byteLength": len(data), "target": 34963})
        accessors.append(
            {"bufferView": len(views) - 1, "componentType": 5125, "count": 3 * len(triangles), "type": "SCALAR"}
        )
        prims.append({"attributes": {"POSITION": 0}, "indices": len(accessors) - 1, "material": len(materials)})
        materials.append({"name": material})
        blocks.append(data)
        offset += len(data)
    _write(path, blocks, views, accessors, [{"name": name, "primitives": prims}], materials)


def write_templates(path: Path, sizes: dict) -> None:
    """A box standing on the ground per object template: {name: (length x, height y, depth z)}."""
    faces = (
        (0, 1, 3),
        (0, 3, 2),
        (4, 6, 7),
        (4, 7, 5),
        (0, 4, 5),
        (0, 5, 1),
        (2, 3, 7),
        (2, 7, 6),
        (0, 2, 6),
        (0, 6, 4),
        (1, 5, 7),
        (1, 7, 3),
    )  # seen from outside, anticlockwise
    blocks, views, accessors, meshes, offset = [], [], [], [], 0
    for name, (ex, height, ez) in sizes.items():
        pts = [(x * ex, y * height, z * ez) for x in (-0.5, 0.5) for y in (0, 1) for z in (-0.5, 0.5)]
        flat_points = array("f", (c for t in faces for i in t for c in pts[i]))
        for data, target, kind, type_, n, extra in (
            (
                flat_points.tobytes(),
                34962,
                5126,
                "VEC3",
                36,
                {"min": [min(flat_points[i::3]) for i in range(3)], "max": [max(flat_points[i::3]) for i in range(3)]},
            ),
            (struct.pack("<36I", *range(36)), 34963, 5125, "SCALAR", 36, {}),
        ):
            views.append({"buffer": 0, "byteOffset": offset, "byteLength": len(data), "target": target})
            accessors.append({"bufferView": len(views) - 1, "componentType": kind, "count": n, "type": type_, **extra})
            blocks.append(data)
            offset += len(data)
        meshes.append(
            {
                "name": name,
                "primitives": [
                    {"attributes": {"POSITION": len(accessors) - 2}, "indices": len(accessors) - 1, "material": 0}
                ],
            }
        )
    _write(path, blocks, views, accessors, meshes, [{"name": "objet"}])


def _write(
    path: Path, blocks: list[bytes], views: list[dict], accessors: list[dict], meshes: list[dict], materials: list[dict]
) -> None:
    binary = b"".join(blocks)
    header = json.dumps(
        {
            "asset": {"version": "2.0", "generator": "route-vers-rally"},
            "scene": 0,
            "scenes": [{"nodes": list(range(len(meshes)))}],
            "nodes": [{"mesh": i, "name": m["name"]} for i, m in enumerate(meshes)],
            "meshes": meshes,
            "materials": materials,
            "accessors": accessors,
            "bufferViews": views,
            "buffers": [{"byteLength": len(binary)}],
        }
    ).encode()
    header += b" " * (-len(header) % 4)
    with open(path, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, 28 + len(header) + len(binary)))
        f.write(struct.pack("<II", len(header), 0x4E4F534A) + header)
        f.write(struct.pack("<II", len(binary), 0x004E4942) + binary)
