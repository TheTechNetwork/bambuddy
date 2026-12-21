"""Keep a plain 3MF assembly together when the slicer CLI loads it.

A 3MF exported by a CAD tool (OpenSCAD, Fusion, FreeCAD...) carries only
geometry: several objects, no slicer project settings, no plates. When the
objects nest inside one another (a print-in-place assembly such as a gear
ring), the desktop slicers ask whether to load them as one object with
several parts. The CLI does not ask: it lays the objects out apart and drops
each one onto the bed, so the assembly comes out as loose pieces.

``merge_nested_parts`` answers that question the way the user would: when
the objects of such a file overlap, it merges them into one mesh at their
designed positions. Print-in-place parts are built with clearance between
them, so one mesh with several shells slices the same as the parts would.
Files with slicer project settings, components, external paths, or objects
that sit apart are returned untouched.
"""

from __future__ import annotations

import copy
import io
import logging
import zipfile

from lxml import etree  # pyright: ignore[reportAttributeAccessIssue]  # lxml ships no stubs for etree

logger = logging.getLogger(__name__)

MODEL_PATH = "3D/3dmodel.model"
CORE_NS = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
PRODUCTION_NS = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"

_Transform = tuple[float, float, float, float, float, float, float, float, float, float, float, float]
_IDENTITY: _Transform = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0)


def _q(tag: str) -> str:
    return f"{{{CORE_NS}}}{tag}"


def _is_project_file(names: list[str]) -> bool:
    """A slicer project keeps its layout in Metadata/*.config; leave it alone."""
    return any(n.startswith("Metadata/") and n.endswith(".config") for n in names)


def _parse_transform(value: str | None) -> _Transform | None:
    if not value:
        return _IDENTITY
    parts = value.split()
    if len(parts) != 12:
        return None
    try:
        m = tuple(float(p) for p in parts)
    except ValueError:
        return None
    return m  # type: ignore[return-value]


def _apply(t: _Transform, x: float, y: float, z: float) -> tuple[float, float, float]:
    # 3MF transforms are row-major 4x3: the point is a row vector.
    return (
        x * t[0] + y * t[3] + z * t[6] + t[9],
        x * t[1] + y * t[4] + z * t[7] + t[10],
        x * t[2] + y * t[5] + z * t[8] + t[11],
    )


def _xy_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    """Do two XY boxes share area (touching edges do not count)?"""
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def merge_nested_parts(data: bytes) -> bytes:
    """Return ``data`` with overlapping plain-3MF objects merged into one."""
    try:
        zin = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return data
    with zin:
        names = zin.namelist()
        if MODEL_PATH not in names or _is_project_file(names):
            return data
        parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True, remove_blank_text=True)
        try:
            root = etree.fromstring(zin.read(MODEL_PATH), parser)
        except etree.XMLSyntaxError:
            return data

        resources = root.find(_q("resources"))
        build = root.find(_q("build"))
        if resources is None or build is None:
            return data
        items = build.findall(_q("item"))
        if len(items) < 2:
            return data

        objects = {o.get("id"): o for o in resources.findall(_q("object"))}
        parts: list[tuple[int, str, list[tuple[int, int, int]]]] = []
        boxes: list[tuple[float, float, float, float]] = []
        for item in items:
            if item.get(f"{{{PRODUCTION_NS}}}path"):
                return data  # geometry in another model file
            obj = objects.get(item.get("objectid"))
            transform = _parse_transform(item.get("transform"))
            if obj is None or transform is None:
                return data
            mesh = obj.find(_q("mesh"))
            if mesh is None:
                return data  # components: a structure this pass does not flatten
            raw = [(v.get("x", "0"), v.get("y", "0"), v.get("z", "0")) for v in mesh.iter(_q("vertex"))]
            if not raw:
                return data
            if transform == _IDENTITY:
                coords = [(float(x), float(y)) for x, y, _ in raw]
                vertex_xml = "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in raw)
            else:
                moved = [_apply(transform, float(x), float(y), float(z)) for x, y, z in raw]
                coords = [(x, y) for x, y, _ in moved]
                vertex_xml = "".join(f'<vertex x="{x!r}" y="{y!r}" z="{z!r}"/>' for x, y, z in moved)
            triangles = [(int(t.get("v1")), int(t.get("v2")), int(t.get("v3"))) for t in mesh.iter(_q("triangle"))]
            xs = [c[0] for c in coords]
            ys = [c[1] for c in coords]
            boxes.append((min(xs), min(ys), max(xs), max(ys)))
            parts.append((len(raw), vertex_xml, triangles))

        if not any(_xy_overlap(boxes[i], boxes[j]) for i in range(len(boxes)) for j in range(i + 1, len(boxes))):
            return data  # separate objects: the slicer may lay them out

        name = next((m.text for m in root.findall(_q("metadata")) if m.get("name") == "Title" and m.text), None)
        merged_id = str(max(int(i) for i in objects if i and i.isdigit()) + 1)
        vertex_xml = "".join(p[1] for p in parts)
        triangle_chunks = []
        offset = 0
        for count, _, triangles in parts:
            triangle_chunks.append(
                "".join(f'<triangle v1="{a + offset}" v2="{b + offset}" v3="{c + offset}"/>' for a, b, c in triangles)
            )
            offset += count

        # A fresh model with the original's header, metadata and non-object
        # resources: detaching the large mesh subtrees from the parsed tree
        # is far slower in lxml than building around them.
        merged_ids = {item.get("objectid") for item in items}
        out_root = etree.Element(root.tag, dict(root.attrib), nsmap=root.nsmap)
        for child in root:
            if child.tag == _q("resources"):
                out_resources = etree.SubElement(out_root, _q("resources"))
                for res in child:
                    if not (res.tag == _q("object") and res.get("id") in merged_ids):
                        out_resources.append(copy.deepcopy(res))
                merged_obj = etree.SubElement(
                    out_resources, _q("object"), id=merged_id, type="model", name=name or "Assembly"
                )
                merged_obj.text = "@@BAMBUDDY_MERGED_MESH@@"
            elif child.tag == _q("build"):
                out_build = etree.SubElement(out_root, _q("build"), dict(child.attrib))
                etree.SubElement(out_build, _q("item"), objectid=merged_id)
            else:
                out_root.append(copy.deepcopy(child))
        root = out_root

        mesh_xml = f"<mesh><vertices>{vertex_xml}</vertices><triangles>{''.join(triangle_chunks)}</triangles></mesh>"
        text = etree.tostring(root, encoding="unicode")
        prefix = root.prefix
        if prefix:
            mesh_xml = mesh_xml.replace("<", f"<{prefix}:").replace(f"<{prefix}:/", f"</{prefix}:")
        model = (
            '<?xml version="1.0" encoding="UTF-8"?>\n' + text.replace("@@BAMBUDDY_MERGED_MESH@@", mesh_xml, 1)
        ).encode()
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
            for info in zin.infolist():
                zout.writestr(info, model if info.filename == MODEL_PATH else zin.read(info.filename))

    logger.info("Merged %d nested parts of a plain 3MF into one object for slicing", len(parts))
    return out.getvalue()
