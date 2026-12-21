"""A plain 3MF whose objects nest (print-in-place) is sliced as one object."""

import io
import zipfile

from lxml import etree

from backend.app.services.plain_3mf_assembly import CORE_NS, MODEL_PATH, merge_nested_parts

NS = {"m": CORE_NS}


def _cube(oid: int, size: float, z0: float = 0.0) -> str:
    h = size / 2
    verts = [(x, y, z) for z in (z0, z0 + 1) for y in (-h, h) for x in (-h, h)]
    tris = [
        (0, 1, 2),
        (1, 3, 2),
        (4, 6, 5),
        (5, 6, 7),
        (0, 4, 1),
        (1, 4, 5),
        (2, 3, 6),
        (3, 7, 6),
        (0, 2, 4),
        (2, 6, 4),
        (1, 5, 3),
        (3, 5, 7),
    ]
    v = "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in verts)
    t = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in tris)
    return f'<object id="{oid}" type="model"><mesh><vertices>{v}</vertices><triangles>{t}</triangles></mesh></object>'


def _3mf(objects: list[str], items: list[str], extra: dict[str, bytes] | None = None, title: str = "Ring") -> bytes:
    model = (
        f'<?xml version="1.0" encoding="UTF-8"?><model unit="millimeter" xmlns="{CORE_NS}">'
        f'<metadata name="Title">{title}</metadata>'
        f"<resources>{''.join(objects)}</resources><build>{''.join(items)}</build></model>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr(MODEL_PATH, model)
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return buf.getvalue()


def _model(data: bytes):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return etree.fromstring(z.read(MODEL_PATH)), z.namelist()


NESTED = _3mf([_cube(1, 10), _cube(2, 20), _cube(3, 30)], [f'<item objectid="{i}"/>' for i in (1, 2, 3)])


def test_nested_objects_become_one_object():
    root, names = _model(merge_nested_parts(NESTED))
    items = root.findall("m:build/m:item", NS)
    assert len(items) == 1
    (obj,) = root.findall("m:resources/m:object", NS)
    assert obj.get("id") == items[0].get("objectid")
    assert obj.get("name") == "Ring"
    assert len(obj.findall(".//m:vertex", NS)) == 24
    assert len(obj.findall(".//m:triangle", NS)) == 36
    # The second shell's triangles point at its own vertices.
    assert max(int(t.get("v3")) for t in obj.findall(".//m:triangle", NS)) == 23
    assert "[Content_Types].xml" in names


def test_parts_keep_their_designed_positions():
    data = _3mf([_cube(1, 10, z0=0), _cube(2, 20, z0=5)], ['<item objectid="1"/>', '<item objectid="2"/>'])
    root, _ = _model(merge_nested_parts(data))
    zs = sorted({float(v.get("z")) for v in root.iter(f"{{{CORE_NS}}}vertex")})
    assert zs == [0.0, 1.0, 5.0, 6.0]


def test_item_transforms_are_applied():
    data = _3mf(
        [_cube(1, 10), _cube(2, 20)],
        ['<item objectid="1" transform="1 0 0 0 1 0 0 0 1 2 3 4"/>', '<item objectid="2"/>'],
    )
    root, _ = _model(merge_nested_parts(data))
    xs = [float(v.get("x")) for v in root.iter(f"{{{CORE_NS}}}vertex")][:8]
    assert min(xs) == -3 and max(xs) == 7


def test_objects_apart_are_left_for_the_slicer_to_lay_out():
    data = _3mf(
        [_cube(1, 10), _cube(2, 10)],
        ['<item objectid="1"/>', '<item objectid="2" transform="1 0 0 0 1 0 0 0 1 50 0 0"/>'],
    )
    assert merge_nested_parts(data) == data


def test_a_slicer_project_is_left_alone():
    data = _3mf(
        [_cube(1, 10), _cube(2, 20)],
        ['<item objectid="1"/>', '<item objectid="2"/>'],
        extra={"Metadata/model_settings.config": b"<config/>"},
    )
    assert merge_nested_parts(data) == data


def test_one_object_is_left_alone():
    data = _3mf([_cube(1, 10)], ['<item objectid="1"/>'])
    assert merge_nested_parts(data) == data


def test_components_are_left_alone():
    comp = '<object id="3" type="model"><components><component objectid="1"/></components></object>'
    data = _3mf([_cube(1, 10), _cube(2, 20), comp], ['<item objectid="3"/>', '<item objectid="2"/>'])
    assert merge_nested_parts(data) == data


def test_not_a_3mf_is_passed_through():
    assert merge_nested_parts(b"solid stl") == b"solid stl"
