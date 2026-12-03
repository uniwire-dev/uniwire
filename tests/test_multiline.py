"""Multi-line power diagram (``views[].kind = "multi-line"``)."""

import re
import xml.etree.ElementTree as ET

import pytest

from tests.conftest import ROOT
from uniwire import load, render_pages, render_svg
from uniwire.layout.multiline import conductors
from uniwire.render import default_view
from uniwire.render.scene import Group, Line, Text, bbox
from uniwire.render.svg import page_to_svg

EXAMPLES = sorted((ROOT / "examples").glob("*.uniwire.json"))

SMALL = {
    "installation": {"earthing": "TN-S", "system": "3P+N", "un_V": 400},
    "sources": [{"type": "grid", "children": [{"type": "board", "id": "TD", "ref": "TD", "children": [
        {"type": "switch_disconnector", "id": "QS", "ref": "-Q0", "poles": "4P", "in_A": 63, "children": [
            {"type": "breaker", "id": "QM", "ref": "-Q1", "poles": "3P+N", "in_A": 16, "children": [
                {"type": "motor", "id": "M1", "label": "Pump", "phases": 3, "p_kW": 4}]},
            {"type": "breaker", "id": "QP", "ref": "-Q2", "poles": "1P+N", "in_A": 16, "phase": "L2",
             "cable": {"cores": "3G", "section_mm2": 2.5}, "children": [
                {"type": "socket", "id": "S1", "label": "Sockets"}]},
            {"type": "rcd", "id": "RCD", "ref": "-F1", "poles": "4P", "in_A": 40, "idn_mA": 30, "children": [
                {"type": "breaker", "id": "QL", "ref": "-Q3", "poles": "1P", "in_A": 10, "phase": "L3", "children": [
                    {"type": "lighting", "id": "L1", "label": "Lights"}]},
                {"type": "breaker", "id": "QC", "ref": "-Q4", "poles": "3P", "in_A": 20,
                 "cable": {"cores": "5G", "section_mm2": 4}, "children": [
                    {"type": "cooking", "id": "C1", "label": "Cooker"}]}]}]}]}]}],
    "views": [{"id": "sld"}, {"id": "ml", "kind": "multi-line"}],
}


def _groups(item, out=None):
    out = [] if out is None else out
    if isinstance(item, Group):
        out.append(item)
        for i in item.items:
            _groups(i, out)
    return out


def _texts(item):
    if isinstance(item, Text):
        return [item.text]
    if isinstance(item, Group):
        return [t for i in item.items for t in _texts(i)]
    return []


def _poles(page, node_id):
    sym = next(g for g in _groups(page.root) if g.id == node_id and (g.cls or "").startswith("ml-sym"))
    poles = [g for g in _groups(sym) if g.cls and g.cls.split()[0] == "pole"]
    return len(poles), sum(1 for g in poles if "pole-n" in g.cls)


def test_conductors_derived_from_the_tree():
    c = conductors(load(SMALL))
    assert c["QS"].inp == ["L1", "L2", "L3", "N", "PE"]
    assert c["QP"].inp == ["L2", "N", "PE"]  # single-phase feeder tapped on its 'phase'
    assert c["S1"].inp == ["L2", "N", "PE"]
    assert c["M1"].inp == ["L1", "L2", "L3", "PE"]  # three-phase motor: no neutral
    assert c["QL"].inp == ["L3", "N", "PE"]  # 1P: the neutral goes straight through
    assert c["QC"].inp == ["L1", "L2", "L3", "N", "PE"]  # 3P + '5G' cable: uncut neutral


def test_cable_cores_and_earthing():
    doc = load({"installation": {"earthing": "TN-C-S", "system": "3P+N"}, "sources": [{"type": "grid", "children": [
        {"type": "board", "id": "B", "children": [
            {"type": "breaker", "id": "A", "poles": "3P", "cable": {"cores": "4G"}, "children": [{"type": "load", "id": "LA"}]},
            {"type": "breaker", "id": "C", "poles": "1P", "cable": {"cores": "3G"}, "children": [{"type": "load", "id": "LC"}]}]}]}]})
    c = conductors(doc)
    assert c[doc.sources[0].id].out == ["L1", "L2", "L3", "PEN"]
    assert c["B"].inp == ["L1", "L2", "L3", "N", "PE"] and c["B"].src["PE"] == "PEN"  # PEN split at the first board
    assert c["A"].inp == ["L1", "L2", "L3", "PE"]
    assert c["C"].inp == ["L1", "N", "PE"]  # no phase given: L1
    tt = load({"installation": {"earthing": "TT", "system": "1P+N"}, "sources": [{"type": "grid", "id": "G", "children": [
        {"type": "board", "id": "B", "children": [{"type": "socket", "id": "S"}, {"type": "lighting", "id": "L"}]}]}]})
    c = conductors(tt)
    assert c["G"].out == ["L1", "N"] and c["B"].src["PE"] is None  # TT: PE from the board's earth electrode


def _tt_incomer(earthing="TT", own_sheet=False):
    board = {"type": "board", "id": "B", "children": [{"type": "socket", "id": "S"}, {"type": "lighting", "id": "L"}]}
    if own_sheet:
        board["own_sheet"] = True
    return load({"installation": {"earthing": earthing, "system": "3P+N"}, "sources": [{"type": "grid", "id": "G", "children": [
        {"type": "main_breaker", "id": "Q0", "poles": "4P", "idn_mA": 500, "cable": {"cores": "5G", "section_mm2": 16, "pe_section_mm2": 16},
         "children": [board]}]}]})


@pytest.mark.parametrize("earthing", ["TT", "IT"])
def test_pe_starts_at_the_first_board(earthing):
    # a 5G cable upstream of the first board does not bring the PE from the supply
    c = conductors(_tt_incomer(earthing))
    assert "PE" not in c["Q0"].inp and "PE" not in c["Q0"].out
    assert "PE" in c["B"].inp and c["B"].src["PE"] is None


def test_pe_of_a_board_on_its_own_sheet():
    doc = _tt_incomer(own_sheet=True)
    pages = render_pages(doc, default_view(doc, kind="multi-line"))
    assert len(pages) == 2
    first, board = (page_to_svg(p) for p in pages)
    assert 'data-uw-cond="PE"' not in first  # the incomer sheet carries the live conductors only
    assert 'data-uw-cond="PE"' in board


def test_render_multiline_small(tmp_path):
    doc = load(SMALL)
    view = default_view(doc, "ml")
    assert view.kind == "multi-line"
    pages = render_pages(doc, view)
    assert len(pages) == 1
    page = pages[0]
    assert _poles(page, "QS") == (4, 0)  # 4P: four identical poles
    assert _poles(page, "QM") == (4, 1)  # 3P+N: three protected poles + unprotected neutral
    assert _poles(page, "QP") == (2, 1)  # 1P+N
    assert _poles(page, "QL") == (1, 0)  # 1P
    assert _poles(page, "RCD") == (4, 0)
    texts = _texts(page.root)
    for name in ("L1", "L2", "L3", "N", "PE", "U", "V", "W", "Multi-line power diagram"):
        assert name in texts, name
    paths = render_svg(doc, tmp_path, "ml", view=view)
    root = ET.parse(paths[0]).getroot()
    assert root.tag.endswith("svg")
    assert 'class="pole pole-n"' in paths[0].read_text("utf-8")


def test_french_title_and_cli_kind(tmp_path):
    from uniwire.cli import main

    d = dict(SMALL, meta={"lang": "fr"}, views=[])
    doc = load(d)
    page = render_pages(doc, default_view(doc, kind="multi-line"))[0]
    assert "Schéma multifilaire de puissance" in _texts(page.root)
    src = tmp_path / "small.uniwire.json"
    import json

    src.write_text(json.dumps(SMALL), "utf-8")
    assert main(["render", str(src), "-o", str(tmp_path / "out"), "--kind", "multi-line"]) == 0
    assert (tmp_path / "out" / "small-multiline.svg").exists()
    assert main(["render", str(src), "-o", str(tmp_path / "out2"), "--view", "ml"]) == 0
    assert (tmp_path / "out2" / "small-multiline.svg").exists()


def test_show_pe_false():
    doc = load(SMALL)
    view = default_view(doc, "ml").model_copy(update={"show_pe": False})
    page = render_pages(doc, view)[0]
    assert "PE" not in _texts(page.root)


def _class_ii_feed(cls="II", sibling=True):
    """TN-S radial: a junction box with a PE terminal, then class II equipment, and a class I socket beside it."""
    children = [
        {"type": "earth_bar", "id": "PE1", "kind": "pe_bar"},
        {"type": "controller", "id": "REL", "protection_class": cls, "symbol_text": "REL", "children": [
            {"type": "contactor", "id": "O1", "poles": "1P", "children": [
                {"type": "heating", "id": "Z1", "protection_class": cls,
                 "cable": {"cores": "2x", "conductors": "L1, N", "section_mm2": 0.75}}]}]},
    ]
    if sibling:
        children.append({"type": "socket", "id": "S", "cable": {"cores": "3G", "section_mm2": 2.5}})
    return load({
        "installation": {"earthing": "TN-S", "system": "1P+N", "un_V": 230},
        "sources": [{"type": "grid", "id": "G", "children": [
            {"type": "board", "id": "B", "children": [
                {"type": "junction_box", "id": "JB", "children": children},
            ]}],
        }],
    })


@pytest.mark.parametrize("cls", ["II", "III"])
def test_class_ii_and_iii_drop_pe_into_the_node_and_below_it(cls):
    c = conductors(_class_ii_feed(cls))
    assert c["B"].inp == ["L1", "N", "PE"] and c["JB"].inp == ["L1", "N", "PE"]
    assert c["PE1"].inp == ["PE"]  # the terminal where the protective conductor ends
    assert "PE" not in c["REL"].inp and "PE" not in c["REL"].out
    assert c["O1"].inp == ["L1", "N"] and c["Z1"].inp == ["L1", "N"]
    assert c["S"].inp == ["L1", "N", "PE"]  # a class I neighbour still takes the PE


def test_class_i_and_omitted_keep_the_pe():
    for cls in (None, "I"):
        node = {"type": "heating", "id": "Z1"}
        if cls:
            node["protection_class"] = cls
        doc = load({"installation": {"earthing": "TN-S", "system": "1P+N"}, "sources": [
            {"type": "grid", "children": [{"type": "board", "id": "B", "children": [node]}]}]})
        assert conductors(doc)["Z1"].inp == ["L1", "N", "PE"]


def test_class_ii_keeps_a_pen():
    """TN-C: the PEN is the neutral. Class II has no PE terminal, and still needs the return conductor."""
    doc = load({"installation": {"earthing": "TN-C", "system": "1P+N"}, "sources": [
        {"type": "grid", "id": "G", "children": [{"type": "load", "id": "L", "protection_class": "II"}]}]})
    assert conductors(doc)["L"].inp == ["L1", "PEN"]


def test_class_ii_incomer_does_not_swallow_a_tt_earth():
    """A class II device above the first board is not the main earthing terminal: PE still starts at the board."""
    doc = load({"installation": {"earthing": "TT", "system": "1P+N"}, "sources": [
        {"type": "grid", "id": "G", "children": [
            {"type": "breaker", "id": "Q", "poles": "2P", "protection_class": "II", "children": [
                {"type": "board", "id": "B", "children": [{"type": "socket", "id": "S"}]}]}]}]})
    c = conductors(doc)
    assert "PE" not in c["Q"].inp and "PE" not in c["Q"].out
    assert "PE" in c["B"].inp and c["B"].src["PE"] is None
    assert "PE" in c["S"].inp


def test_class_ii_drawing_stops_the_pe_and_marks_the_symbol():
    doc = _class_ii_feed()
    page = render_pages(doc, default_view(doc, kind="multi-line"))[0]
    svg = page_to_svg(page)
    root = ET.fromstring(svg.encode("utf-8"))

    def edge_conds(nid):
        out = []
        for g in root.iter():
            if g.attrib.get("data-uw-edge") != nid:
                continue
            out += [e.attrib.get("data-uw-cond") for e in g.iter() if e.attrib.get("data-uw-cond")]
        return out

    assert "PE" not in edge_conds("REL") and "PE" not in edge_conds("Z1")
    assert "PE" in svg  # still drawn up to the junction box and its PE terminal
    assert "Class II" in _texts(page.root)
    assert 'class="protection-class"' in svg
    sld = render_pages(doc, default_view(doc))[0]
    assert "Class II" in _texts(sld.root)
    assert 'class="protection-class"' in page_to_svg(sld)


@pytest.mark.parametrize("kind", ["board", "busbar", "junction_box"])
def test_class_ii_enclosure_drops_pe_unless_it_carries_the_cpc_through(kind):
    """Class II means no earth terminal, on an enclosure too. pe_through is the opt-in that still carries the CPC."""
    stopped = load({"installation": {"earthing": "TN-S", "system": "1P+N"}, "sources": [
        {"type": "grid", "children": [
            {"type": "junction_box", "id": "JB", "children": [
                {"type": "earth_bar", "id": "PE1", "kind": "pe_bar"},
                {"type": kind, "id": "ENCL", "ref": "-A1", "protection_class": "II", "children": [
                    {"type": "socket", "id": "S"}]},
            ]},
        ]}]})
    c = conductors(stopped)
    assert "PE" in c["JB"].inp and c["PE1"].inp == ["PE"]
    assert "PE" not in c["ENCL"].inp and "PE" not in c["ENCL"].out and "PE" not in c["S"].inp
    assert not [f for f in __import__("uniwire").check(stopped) if f.rule == "core.class-ii-enclosure"]
    carried = load({"installation": {"earthing": "TN-S", "system": "1P+N"}, "sources": [
        {"type": "grid", "children": [
            {"type": kind, "id": "ENCL", "ref": "-A1", "protection_class": "II", "pe_through": True, "children": [
                {"type": "socket", "id": "S"},
                {"type": "heating", "id": "Z", "protection_class": "II"},
            ]},
        ]}]})
    c = conductors(carried)
    assert "PE" in c["ENCL"].inp and "PE" in c["ENCL"].out
    assert c["S"].inp == ["L1", "N", "PE"]
    assert "PE" not in c["Z"].inp
    found = [f for f in __import__("uniwire").check(carried) if f.rule == "core.class-ii-enclosure"]
    assert len(found) == 1 and found[0].level == "info" and found[0].node == "ENCL"
    assert "-A1" in found[0].message and "II" in found[0].message and "pe_through" in found[0].message


def test_class_ii_keeps_a_lone_pe_conductor():
    """PE is dropped only when another conductor remains. A node fed by nothing but PE keeps that conductor."""
    doc = load({"installation": {"earthing": "TN-S", "system": "1P+N"}, "sources": [
        {"type": "grid", "children": [{"type": "board", "id": "B", "children": [
            {"type": "earth_bar", "id": "PE1", "kind": "pe_bar", "children": [
                {"type": "load", "id": "L", "protection_class": "II", "symbol_text": "X"}]}]}]}]})
    assert conductors(doc)["L"].inp == ["PE"]
    assert conductors(doc)["PE1"].inp == ["PE"]


@pytest.mark.parametrize("path", EXAMPLES, ids=[p.name.split(".")[0] for p in EXAMPLES])
def test_every_example_renders_in_multiline(path):
    doc = load(path)
    pages = render_pages(doc, default_view(doc, kind="multi-line"))
    assert pages
    for page in pages:
        b = bbox(page.root)
        assert b is not None
        assert b[0] >= -0.01 and b[1] >= -0.01 and b[2] <= page.width + 0.01 and b[3] <= page.height + 0.01
        svg = page_to_svg(page)
        ET.fromstring(svg.encode("utf-8"))
        scale = re.search(r">(?:scale|échelle) ([\d.,]+)<", svg)
        assert scale is None or float(scale[1].replace(",", ".")) >= 0.5


def test_auxiliary_devices_and_signal_links():
    """Devices beside the tree and the control / data links, routed as in the single-line diagram; a PLC
    drawn with its modules, its links leaving from the module they use."""
    doc = load({**SMALL,
                "sources": [{**SMALL["sources"][0], "children": [{**SMALL["sources"][0]["children"][0], "children": [
                    *SMALL["sources"][0]["children"][0]["children"],
                    {"type": "breaker", "id": "QA", "ref": "-Q9", "poles": "1P+N", "in_A": 2, "children": [
                        {"type": "plc", "id": "PLC", "ref": "-A1", "family": "S7-1200",
                         "modules": [{"slot": 1, "kind": "do"}]}]}]}]}],
                "devices": [{"type": "controller", "id": "RLY", "ref": "-K9", "label": "Pump relay"}],
                "links": [{"kind": "control", "from": "PLC", "from_port": "1.0", "to": "QM"},
                          {"kind": "data", "from": "PLC", "to": "RLY", "protocol": "Modbus"}]})
    page = render_pages(doc, default_view(doc, kind="multi-line").model_copy(update={"auxiliaries": True}))[0]
    groups = _groups(page.root)
    kinds = {g.attrs.get("data-uw-kind") for g in groups if "uw-link" in (g.cls or "")}
    assert {"control", "data"} <= kinds
    assert any(g.id == "RLY" for g in groups)  # the auxiliary device is drawn
    texts = _texts(page.root)
    assert "1.0" in texts and "DO" in texts  # port label, module of the PLC
    from tests.drawing_audit import audit

    assert audit(page.root) == []


def test_earthing_conductors_of_special_nodes():
    doc = load({
        "installation": {"earthing": "TN-S", "system": "3P+N", "un_V": 400},
        "sources": [{"type": "grid", "children": [{"type": "board", "id": "TD", "children": [
            {"type": "earth_bar", "id": "MET", "ref": "-PE", "kind": "equipotential"},
            {"type": "breaker", "id": "Q5", "poles": "1P+N", "in_A": 10, "children": [
                {"type": "transformer", "id": "T5", "kind": "isolation", "sn_kVA": 0.1, "u1_V": 230, "u2_V": 12,
                 "children": [{"type": "lighting", "id": "L5", "un_V": 12}]}]}]}]}],
        "views": [{"id": "ml", "kind": "multi-line"}],
    })
    info = conductors(doc)
    assert info["MET"].inp == ["PE"]  # an equipotential bar is on the protective conductor only
    assert info["T5"].inp == ["L1", "N", "PE"]
    assert info["T5"].out == ["L1", "N"]  # single-phase safety extra-low voltage: two conductors, not earthed
    render_pages(doc, doc.views[0])


def test_transfer_link_feeds_neutral_from_a_pen():
    doc = load(json_example("27_standby_generator_ats_load_shedding"))
    page = render_pages(doc, type(doc.views[0])(id="ml", kind="multi-line"))[0]
    link = next(g for g in _groups(page.root) if "ml-link-transfer" in (g.cls or ""))
    conds = {g.attrs.get("data-uw-cond") for g in _groups(link)} - {None}
    assert {"L1", "L2", "L3", "N"} <= conds  # the genset's PEN feeds the neutral of the 4-pole ATS


def test_plc_protocols_cut_on_whole_names():
    from uniwire.labels import _protocols
    assert _protocols(["EtherNet/IP", "Modbus TCP", "CANopen"]) == "EtherNet/IP, Modbus TCP …"
    assert _protocols(["PROFINET", "Modbus TCP"]) == "PROFINET, Modbus TCP"


def json_example(name):
    import json
    return json.loads((ROOT / "examples" / f"{name}.uniwire.json").read_text(encoding="utf-8"))


def test_split_phase_two_pole_and_pen_split_at_tn_s_board():
    info = conductors(load(json_example("39_hybrid_inverter_backup_us")))
    assert info["MB"].inp == ["L1", "L2", "N", "PE"]  # a 2P main breaker on L1 and L2, the neutral through
    info = conductors(load(json_example("33_workshop_metering_cts")))
    assert info["SDB"].inp == ["L1", "L2", "L3", "N", "PE"]  # TN-S board of a TN-C installation: PEN split
    assert "PEN" not in info["Q51"].inp


def test_single_phase_drive_feeds_a_three_phase_motor():
    doc = load({"installation": {"earthing": "TN-S", "system": "1P+N"}, "sources": [{"type": "grid", "children": [
        {"type": "breaker", "id": "F1", "poles": "1P+N", "cable": {"cores": "3G", "section_mm2": 2.5}, "children": [
            {"type": "motor_starter", "id": "T1", "method": "vfd", "children": [
                {"type": "motor", "id": "M1", "phases": 3}]}]}]}]})
    info = conductors(doc)
    assert info["T1"].inp == ["L1", "N", "PE"] and info["T1"].out == ["L1", "L2", "L3", "PE"]
    assert info["M1"].inp == ["L1", "L2", "L3", "PE"]
    page = render_pages(doc, default_view(doc, kind="multi-line"))[0]
    texts = _texts(page.root)
    assert texts.count("3G2.5") == 1  # beside its breaker only: the cable feeds the drive, not the motor behind it



def test_single_phase_drive_feeds_three_phases_through_a_device_below_it():
    doc = load({"installation": {"earthing": "TN-S", "system": "1P+N"}, "sources": [{"type": "grid", "children": [
        {"type": "breaker", "id": "F1", "poles": "1P+N", "children": [
            {"type": "motor_starter", "id": "T1", "method": "vfd", "children": [
                {"type": "breaker", "id": "Q2", "poles": "3P", "children": [{"type": "motor", "id": "M1"}]}]}]},
        {"type": "breaker", "id": "F2", "poles": "1P+N", "children": [
            {"type": "motor_starter", "id": "T2", "method": "vfd", "children": [
                {"type": "breaker", "id": "Q3", "children": [{"type": "motor", "id": "M2", "phases": 3}]}]}]},
        {"type": "breaker", "id": "F3", "poles": "1P+N", "children": [
            {"type": "motor_starter", "id": "T3", "method": "vfd", "children": [
                {"type": "motor", "id": "M3", "phases": 1}]}]}]}]})
    info = conductors(doc)
    for t, q, m in (("T1", "Q2", "M1"), ("T2", "Q3", "M2")):
        assert info[t].out == ["L1", "L2", "L3", "PE"], t  # a three-pole device or a three-phase motor below
        assert info[q].inp == ["L1", "L2", "L3", "PE"] and info[m].inp == ["L1", "L2", "L3", "PE"], q
    assert info["T3"].out == ["L1", "N", "PE"]  # a single-phase motor: the drive passes its supply on

def test_dc_motor_and_transformer_pe():
    page = render_pages(load(json_example("11_tiny_house_off_grid_pv")), default_view(
        load(json_example("11_tiny_house_off_grid_pv")), kind="multi-line"))[0]
    pump = next(g for g in _groups(page.root) if "ml-motor" in (g.cls or ""))
    assert "=" in _texts(pump) and "1~" not in _texts(pump)
    doc = load(json_example("30_station_traitement_eau_it"))
    pages = render_pages(doc, default_view(doc, kind="multi-line"))
    tr = next(g for p in pages for g in _groups(p.root) if g.id == "T2")
    pe = next(g for g in _groups(tr) if (g.attrs or {}).get("data-uw-cond") == "PE")
    circles = [i for i in tr.items if type(i).__name__ == "Circle" and i.r > 2]
    edge = max(c.c[0] + c.r for c in circles)
    xs = [x for i in pe.items for x, _ in i.points[2:]]
    assert min(xs) > edge  # the PE jogs above the windings and passes beside them, never into them


def test_annotation_does_not_repeat_what_the_label_says():
    """A characteristic the label already gives ('25 kVA' in '25 kVA spare unit') is not written again below it."""
    doc = load({"sources": [{"type": "grid", "children": [{"type": "breaker", "children": [
        {"type": "transformer", "id": "T", "ref": "-T1", "label": "25 kVA spare unit", "sn_kVA": 25, "u1_V": 400,
         "u2_V": 230, "children": [{"type": "load", "p_kW": 2}]}]}]}]})
    texts = [t.text for pg in render_pages(doc, default_view(doc, kind="multi-line"))
             for t in _all_texts(pg.root)]
    assert "25 kVA spare unit" in texts
    assert "25 kVA" not in texts


def _all_texts(item):
    if isinstance(item, Text):
        return [item]
    return [t for i in item.items for t in _all_texts(i)] if isinstance(item, Group) else []


BYPASS = {
    "installation": {"earthing": "TN-S", "system": "3P", "un_V": 400},
    "sources": [{"type": "grid", "children": [{"type": "board", "id": "B", "children": [
        {"type": "contactor", "id": "K1", "ref": "-K1", "poles": "3P", "in_A": 40, "children": [
            {"type": "motor_starter", "id": "U1", "ref": "-U1", "method": "soft_starter", "in_A": 38, "children": [
                {"type": "motor", "id": "M1", "phases": 3, "p_kW": 18.5}]}]}]}]}],
    "links": [{"kind": "bypass", "from": "K1", "to": "M1",
               "device": {"type": "contactor", "id": "K2", "ref": "-K2", "poles": "3P", "in_A": 40}}],
    "views": [{"id": "ml", "kind": "multi-line"}],
}


def test_link_device_drawn_without_room_on_the_lanes():
    # the bypass runs alongside its device: no horizontal room, so its contactor goes on the verticals
    root = render_pages(load(BYPASS))[0].root
    dev = [g for g in _groups(root) if g.id == "K2" and "ml-link-device" in (g.cls or "")]
    assert len(dev) == 1 and len([g for g in _groups(dev[0]) if "pole" in (g.cls or "").split()]) == 3
    link = next(g for g in _groups(root) if "ml-link-bypass" in (g.cls or ""))
    conds = {g.attrs.get("data-uw-cond") for g in _groups(link) if g.attrs and g.attrs.get("data-uw-cond")}
    assert "PE" not in conds  # a bypass parallels the live conductors only
    motor = next(g for g in _groups(root) if g.id == "M1")
    lowest = max(b[3] for g in _groups(link) if (b := bbox(g)) is not None)
    assert lowest <= bbox(motor)[1] + 0.1  # it reaches the motor's terminals, never below the motor


def test_odd_x_cores_are_a_guess_after_what_the_node_states():
    def doc(cable):
        return load({"installation": {"earthing": "TN-S", "system": "3P", "un_V": 400},
                     "sources": [{"type": "grid", "children": [{"type": "breaker", "id": "Q", "poles": "3P", "children": [
                         {"type": "motor", "id": "M", "phases": 3, "cable": cable}]}]}]})

    for cable in ({"cores": "3x", "section_mm2": 95, "pe_section_mm2": 50}, {"cores": "3x", "section_mm2": 2.5}):
        assert conductors(doc(cable))["M"].inp == ["L1", "L2", "L3", "PE"]


def test_board_frame_holds_a_link_between_its_devices():
    root = render_pages(load(BYPASS))[0].root
    frame, dev = (bbox(next(g for g in _groups(root) if g.id == i)) for i in ("B", "K2"))
    texts = next(g for g in _groups(root) if "ml-link-bypass" in (g.cls or ""))
    assert frame[0] <= min(dev[0], bbox(texts)[0])


def test_motor_without_phases_drawn_as_its_feeder():
    doc = load({"installation": {"earthing": "TT", "system": "3P+N", "un_V": 400},
                "sources": [{"type": "grid", "children": [{"type": "board", "id": "B", "children": [
                    {"type": "breaker", "id": "Q1", "poles": "1P+N", "in_A": 16, "children": [{"type": "motor", "id": "M1"}]},
                    {"type": "breaker", "id": "Q2", "poles": "3P", "in_A": 16, "children": [{"type": "motor", "id": "M2"}]}]}]}],
                "views": [{"id": "sl"}, {"id": "ml", "kind": "multi-line"}]})
    for view in doc.views:
        root = render_pages(doc, view)[0].root
        marks = {i: [t for t in _texts(next(g for g in _groups(root) if g.id == i)) if "~" in t] for i in ("M1", "M2")}
        assert marks == {"M1": ["1~"], "M2": ["3~"]}, view.id



TALL = {  # a board that is the whole sheet, drawn too tall by its control transformer branch
    "installation": {"earthing": "TN-S", "system": "3P+N", "un_V": 400},
    "sources": [{"type": "grid", "id": "G", "children": [{"type": "board", "id": "B", "children": [
        {"type": "breaker", "id": "QG", "in_A": 32, "poles": "4P", "children": [{"type": "busbar", "id": "BB", "children": [
            *[{"type": "breaker", "id": f"Q{i}", "in_A": 10, "poles": "3P", "children": [
                {"type": "contactor", "id": f"K{i}", "in_A": 9, "poles": "3P", "children": [
                    {"type": "motor", "id": f"M{i}", "phases": 3, "p_kW": 1.5}]}]} for i in (1, 2)],
            {"type": "breaker", "id": "F2", "in_A": 6, "poles": "2P", "children": [
                {"type": "transformer", "id": "T1", "sn_kVA": 0.5, "u1_V": 400, "u2_V": 230, "children": [
                    {"type": "busbar", "id": "B2", "children": [
                        {"type": "breaker", "id": "F3", "in_A": 6, "poles": "2P", "children": [
                            {"type": "power_supply", "id": "U1", "u2_V": 24, "children": [
                                {"type": "breaker", "id": "F6", "in_A": 2, "poles": "1P", "children": [
                                    {"type": "busbar", "id": "B3", "children": [
                                        {"type": "fuse", "id": f"FS{i}", "in_A": 2, "children": [{"type": "load"}]}
                                        for i in (1, 2)]}]}]}]},
                        {"type": "breaker", "id": "F4", "in_A": 2, "poles": "2P", "children": [{"type": "load"}]}]}]}]}]}]}]}]}],
    "views": [{"id": "ml", "kind": "multi-line", "paper": "A4"}],
}


def test_tall_sheet_split_by_branch_never_leaving_only_the_supply():
    from uniwire.layout.multiline import _Assigner, _fit, _layout, plan_multiline
    from uniwire.resolve import build_index

    doc = load(TALL)
    view, index = doc.views[0], build_index(doc)
    info = _Assigner(doc, True).info
    specs = plan_multiline(doc, view, index, info)
    # the tall branch below its breaker (which stays in the board), not the board that is the whole sheet
    assert len(specs) == 2 and specs[0].detached == {"T1"}
    for s in specs:
        assert _fit(_layout(doc, view, s, index, info, annex=False), view) >= view.min_scale


def test_long_device_text_wrapped_whole_in_the_multi_line_view():
    from tests.drawing_audit import audit

    long = "Electronic reverse current blocking module with dual transistors"
    d = {"uniwire": "1.0.0-draft", "installation": {"earthing": "TN-S", "system": "3P+N", "un_V": 400},
         "views": [{"kind": "multi-line"}],
         "sources": [{"type": "grid", "id": "G", "children": [
             {"type": "switch_disconnector", "id": "Q1", "ref": "-Q1", "label": long, "in_A": 32, "poles": "4P",
              "children": [{"type": "load", "id": "L1", "label": "Load"}]}]}]}
    doc = load(d)
    findings = [f for pg in render_pages(doc, default_view(doc, kind="multi-line")) for f in audit(pg.root)]
    assert not [f for f in findings if f.kind in ("truncated", "small_text")], findings


def test_device_without_poles_never_on_the_neutral_when_it_never_acts_on_it():
    from types import SimpleNamespace

    from uniwire.layout.multiline import switched
    conds = ["L1", "L2", "L3", "N", "PE"]
    for t in ("thermal_relay", "fuse"):
        assert switched(SimpleNamespace(type=t, poles=None), conds) == (["L1", "L2", "L3"], []), t
    assert switched(SimpleNamespace(type="contactor", poles=None), conds) == (["L1", "L2", "L3", "N"], [])
    assert switched(SimpleNamespace(type="thermal_relay", poles="4P"), conds) == (["L1", "L2", "L3", "N"], [])


def test_device_switches_as_many_live_conductors_as_it_has_poles():
    from types import SimpleNamespace

    from uniwire.layout.multiline import switched

    def sw(poles, conds, t="contactor"):
        return switched(SimpleNamespace(type=t, poles=poles), conds)[0]

    assert sw("3P", ["L1", "N", "PE"]) == ["L1", "N"]  # a pole left for the neutral: it is switched too
    assert sw("3P", ["L1", "L2", "L3", "N", "PE"]) == ["L1", "L2", "L3"]  # the neutral goes straight through
    assert sw("1P", ["L1", "N", "PE"], "breaker") == ["L1"]
    assert sw("1P", ["L+", "L-", "PE"], "breaker") == ["L+"]  # one pole on a DC line: the positive conductor
    assert sw("2P", ["L+", "L-", "PE"], "breaker") == ["L+", "L-"]


def _parallel_doc():
    return load({"installation": {"earthing": "TN-S", "system": "3P+N"}, "sources": [{"type": "grid", "children": [
        {"type": "board", "id": "B", "children": [
            {"type": "voltage_indicator", "id": "P1"},
            {"type": "insulation_monitor", "id": "P2"},
            {"type": "breaker", "id": "Q1", "poles": "4P", "children": [
                {"type": "instrument_transformer", "id": "T1", "kind": "toroid", "children": [{"type": "load", "id": "L1"}]}]},
            {"type": "breaker", "id": "Q2", "poles": "4P", "children": [
                {"type": "instrument_transformer", "id": "T2", "kind": "vt", "children": [{"type": "load", "id": "L2"}]}]}]}]}]})


def test_devices_in_parallel_take_the_conductors_they_use_and_pass_them_on():
    doc = _parallel_doc()
    info = conductors(doc)
    assert info["P1"].inp == ["L1", "L2", "L3", "N"]  # across the live conductors, not on the PE
    assert info["P2"].inp == ["L1", "L2", "L3", "N", "PE"]  # between the network and earth
    assert info["T2"].out == ["L1", "L2", "L3", "N", "PE"] and info["L2"].inp == info["T2"].inp
    page = render_pages(doc, default_view(doc, kind="multi-line"))[0]
    groups = {g.id: g for g in _groups(page.root) if g.id}
    def kinds(g):
        out = []
        for i in g.items:
            out += kinds(i) if isinstance(i, Group) else [type(i).__name__]
        return out
    assert kinds(groups["T1"]).count("Ellipse") == 1  # one ring around the live conductors
    assert kinds(groups["T2"]).count("Rect") == 1 and kinds(groups["T2"]).count("Circle") >= 4  # box, junctions


def test_converters_drawn_in_the_direction_they_convert():
    doc = load({"installation": {"earthing": "TN-S", "system": "1P+N"}, "sources": [
        {"type": "pv_array", "children": [{"type": "inverter", "id": "U1", "children": [
            {"type": "breaker", "id": "Q1", "poles": "1P+N", "children": [{"type": "load", "id": "L1"}]}]}]},
        {"type": "battery", "children": [{"type": "power_supply", "id": "T2", "children": [{"type": "load", "id": "L2"}]}]},
        {"type": "grid", "children": [{"type": "power_supply", "id": "T3", "children": [{"type": "load", "id": "L3"}]}]}]})
    info = conductors(doc)
    assert info["U1"].inp == ["L+", "L-"] and info["U1"].out == ["L1", "N", "PE"]  # an inverter fed in DC gives AC
    assert info["Q1"].inp == ["L1", "N", "PE"]
    assert info["T2"].out == ["L+", "L-"] and info["T3"].out == ["L+", "L-"]
    page = render_pages(doc, default_view(doc, kind="multi-line"))[0]
    marks = {g.id: [t.text for t in g.items if isinstance(t, Text)] for g in _groups(page.root) if g.id in ("U1", "T2", "T3")}
    assert marks == {"U1": ["=", "~"], "T2": ["=", "="], "T3": ["~", "="]}


def _panel_with_auxiliaries(auxiliaries=None) -> dict:
    """A panel fed by a grid or (transfer link) a generator: a PLC, a terminal block and a meter outside the tree,
    reached by control, data and measure links; a meter and a contactor in the tree."""
    ml = {"id": "ml", "kind": "multi-line"}
    if auxiliaries is not None:
        ml["auxiliaries"] = auxiliaries
    return {
        "installation": {"earthing": "TN-S", "system": "3P+N", "un_V": 400},
        "sources": [
            {"id": "S1", "type": "grid", "children": [{"id": "MB", "type": "board", "ref": "=MB", "children": [
                {"id": "Q0", "type": "transfer_switch", "ref": "-Q0", "poles": "4P", "in_A": 63, "children": [
                    {"id": "PM", "type": "meter", "ref": "-P0"},
                    {"id": "W1", "type": "busbar", "children": [
                        {"id": "Q1", "type": "breaker", "ref": "-Q1", "in_A": 16, "children": [
                            {"id": "KM1", "type": "contactor", "ref": "-KM1", "children": [
                                {"id": "M1", "type": "motor", "p_kW": 4, "label": "Pump"}]}]},
                        {"id": "Q2", "type": "breaker", "ref": "-Q2", "in_A": 10, "poles": "1P+N", "children": [
                            {"id": "L2", "type": "lighting", "p_kW": 0.5}]}]}]}]}]},
            {"id": "S2", "type": "generator", "sn_kVA": 30, "children": [
                {"id": "QG", "type": "breaker", "ref": "-QG", "in_A": 63, "poles": "4P"}]},
        ],
        "devices": [{"id": "PLC", "type": "controller", "ref": "-A1", "label": "Pump controller"},
                    {"id": "XT", "type": "terminal_block", "ref": "-X1"},
                    {"id": "PE1", "type": "meter", "ref": "-P1"}],
        "links": [{"kind": "transfer", "from": "QG", "to": "Q0"},
                  {"kind": "control", "from": "PLC", "to": "KM1"},
                  {"kind": "data", "from": "PLC", "to": "PE1", "protocol": "Modbus"},
                  {"kind": "measure", "from": "PE1", "to": "Q2"},
                  {"kind": "control", "from": "XT", "to": "PLC"}],
        "views": [ml],
    }


@pytest.mark.parametrize("auxiliaries", [None, False])
def test_multi_line_view_draws_the_power_parts_only(auxiliaries):
    """By default a multi-line view is the power diagram: the tree (a meter or a contactor in it included) and the
    power links; the devices outside the tree and the control, data and measure links are left out."""
    doc = load(_panel_with_auxiliaries(auxiliaries))
    page = render_pages(doc, doc.views[0])[0]
    groups = _groups(page.root)
    ids = {g.id for g in groups}
    assert {"PM", "KM1", "M1", "QG", "Q0"} <= ids
    assert not ids & {"PLC", "XT", "PE1"}
    kinds = {g.attrs.get("data-uw-kind") for g in groups if "uw-link" in (g.cls or "")}
    assert kinds == {"transfer"}


def test_multi_line_view_with_auxiliaries_draws_them_and_their_links():
    doc = load(_panel_with_auxiliaries(True))
    page = render_pages(doc, doc.views[0])[0]
    groups = _groups(page.root)
    assert {"PM", "KM1", "M1", "QG", "Q0", "PLC", "XT", "PE1"} <= {g.id for g in groups}
    kinds = {g.attrs.get("data-uw-kind") for g in groups if "uw-link" in (g.cls or "")}
    assert kinds == {"transfer", "control", "data", "measure"}
def test_protective_conductor_dash_dot_without_colours():
    """Without a colour mode, the PE of a multi-line sheet is drawn dash-dot and black, the live conductors solid;
    with the conductor colours it is green/yellow, solid."""
    from uniwire.render.scene import Line, Polyline

    def strokes(item, cond=None):
        if isinstance(item, Group):
            c = item.attrs.get("data-uw-cond", cond)
            return [s for i in item.items for s in strokes(i, c)]
        return [(cond, item)] if isinstance(item, (Line, Polyline)) and not getattr(item, "closed", False) else []

    plain = strokes(render_pages(load(SMALL), load(SMALL).views[1])[0].root)
    assert any(c == "PE" for c, _ in plain)
    assert all(s.style.dash and s.style.color == "#000000" for c, s in plain if c == "PE")
    assert not any(s.style.dash for c, s in plain if c in ("L1", "L2", "L3", "N"))
    coloured = {**SMALL, "views": [{"id": "ml", "kind": "multi-line", "color": "conductors"}]}
    assert not any(s.style.dash for c, s in strokes(render_pages(load(coloured))[0].root)
                   if c == "PE" and s.style.color != "#f2c500")


def test_controller_feeding_a_three_phase_motor_from_a_dc_line_makes_its_phases():
    """An electronic speed controller on a DC line feeding a motor declared three-phase gives it three conductors
    (U V W at the motor), as a drive does; the single-line view draws the motor 3~, not as a DC motor. A
    controller feeding a DC motor keeps the DC pair."""
    doc = load({"installation": {"system": "DC", "un_V": 48}, "sources": [{"type": "battery", "children": [
        {"type": "fuse", "in_A": 40, "children": [
            {"type": "controller", "id": "SC", "symbol_text": "SC", "children": [
                {"type": "motor", "id": "M3", "phases": 3}]},
            {"type": "controller", "id": "HB", "symbol_text": "HB", "children": [{"type": "motor", "id": "MD"}]}]}]}],
        "views": [{"id": "sld"}, {"id": "ml", "kind": "multi-line"}]})
    c = conductors(doc)
    assert c["SC"].inp == ["L+", "L-"] and c["SC"].out == ["L1", "L2", "L3"]
    assert c["M3"].inp == ["L1", "L2", "L3"]
    assert c["MD"].inp == ["L+", "L-"]
    ml = _texts(render_pages(doc, doc.views[1])[0].root)
    assert all(t in ml for t in ("U", "V", "W", "3~"))
    sld = next(g for g in _groups(render_pages(doc, doc.views[0])[0].root) if g.id == "M3")
    assert "3~" in _texts(sld)


def test_surge_protector_leads_keep_their_conductor_colour():
    """With the conductor colours, the leads of a surge protector to its phases and to the PE are drawn in the
    colour of their conductor (they were black); the surge elements themselves stay black."""
    from uniwire.render.scene import Line

    doc = load({"installation": {"system": "3P+N", "earthing": "TN-S", "un_V": 400}, "sources": [{"type": "grid", "children": [
        {"type": "board", "children": [{"type": "spd", "id": "SPD", "spd_type": "2"},
                                       {"type": "breaker", "in_A": 16, "poles": "3P+N", "children": [{"type": "load"}]}]}]}],
        "views": [{"id": "ml", "kind": "multi-line", "color": "conductors"}]})
    spd = next(g for g in _groups(render_pages(doc)[0].root) if g.id == "SPD" and (g.cls or "").startswith("ml-sym"))
    leads = [i for g in _groups(spd) if g.attrs.get("data-uw-cond", "L2") != "L2"  # L2: black in the IEC colours
             for i in g.items if isinstance(i, Line)]
    assert len(leads) >= 7  # two per live conductor but L2, the PE and the bar
    assert all(i.style.color != "#000000" for i in leads)


def test_generator_feeding_dc_equipment_is_a_dc_machine():
    """A generator whose line leads, through protections only, to a DC/DC converter (an alternator with its
    rectifier) is a DC source in an AC installation: L+ L- and 'G =' in both views, not 'G 1~' with L1 N. A
    generator feeding a board keeps the system of the installation."""
    doc = load({"installation": {"system": "1P+N", "earthing": "TN-S", "un_V": 230}, "sources": [
        {"type": "generator", "id": "ALT", "un_V": 12, "children": [{"type": "fuse", "in_A": 100, "children": [
            {"type": "dc_converter", "children": [{"type": "battery", "un_V": 48}]}]}]},
        {"type": "generator", "id": "GEN", "children": [{"type": "board", "children": [
            {"type": "breaker", "in_A": 16, "children": [{"type": "socket"}]}]}]}],
        "views": [{"id": "sld"}, {"id": "ml", "kind": "multi-line"}]})
    c = conductors(doc)
    assert c["ALT"].out == ["L+", "L-"] and c["GEN"].out[:2] == ["L1", "N"]
    for view in doc.views:
        groups = _groups(render_pages(doc, view)[0].root)
        alt = next(g for g in groups if g.id == "ALT" and _texts(g))
        gen = next(g for g in groups if g.id == "GEN" and _texts(g))
        assert "=" in _texts(alt) and "1~" not in _texts(alt), view.kind
        assert "1~" in _texts(gen), view.kind


def _earthed(page) -> set[str]:
    """Conductors drawn hooked to an earth symbol: three stacked bars, each two thirds as long as the one above."""
    def earth(g):
        w = [abs(i.a[0] - i.b[0]) for i in g.items if isinstance(i, Line) and abs(i.a[1] - i.b[1]) < 1e-6]
        return any(abs(w[k + 1] - w[k] * 2 / 3) < 1e-3 and abs(w[k + 2] - w[k] / 3) < 1e-3 for k in range(len(w) - 2))
    return {g.attrs["data-uw-cond"] for g in _groups(page.root) if "data-uw-cond" in g.attrs and earth(g)}


@pytest.mark.parametrize("root, system, earthing", [("busbar", "DC", None), ("dc_converter", "DC", None),
                                                    ("board", "3P+N", "TN-S"), ("busbar", "1P+N", "TT")])
def test_live_conductors_of_an_unfed_root_are_never_earthed(root, system, earthing):
    doc = load({"installation": {"system": system, "earthing": earthing}, "sources": [{"type": root, "id": "R", "children": [
        {"type": "fuse", "id": "F1", "poles": "1P", "children": [{"type": "load", "id": "L1"}]},
        {"type": "breaker", "id": "Q2", "children": [{"type": "load", "id": "L2"}]}]}]})
    page = render_pages(doc, default_view(doc, kind="multi-line"))[0]
    info = conductors(doc)
    assert all(s is None for s in info["R"].src.values())  # every conductor starts at the root
    assert _earthed(page) == ({"PE"} if earthing else set())  # the PE alone, where it starts
    texts = _texts(page.root)
    assert all(c in texts for c in info["R"].inp)  # each incoming conductor named


@pytest.mark.parametrize("feeder, supply", [
    ({"type": "breaker", "id": "Q", "children": [{"type": "socket", "id": "X"}]}, ["L1", "N", "PE"]),
    ({"type": "breaker", "id": "Q", "children": [{"type": "load", "id": "X"}]}, ["L1", "N", "PE"]),
    ({"type": "breaker", "id": "Q", "phase": "L2", "children": [{"type": "lighting", "id": "X"}]},
     ["L1", "L2", "L3", "N", "PE"]),
    ({"type": "breaker", "id": "Q", "poles": "3P", "children": [{"type": "motor", "id": "X", "phases": 3}]},
     ["L1", "L2", "L3", "PE"]),
    ({"type": "breaker", "id": "Q", "poles": "4P", "children": [{"type": "load", "id": "X"}]},
     ["L1", "L2", "L3", "N", "PE"]),
])
def test_undeclared_system_drawn_from_what_the_devices_state(feeder, supply):
    # no system anywhere: never three phases nobody asked for; nothing stated is one phase and the neutral
    doc = load({"sources": [{"type": "grid", "id": "G", "children": [{"type": "board", "id": "B", "children": [feeder]}]}]})
    info = conductors(doc)
    assert info["G"].out == supply and info["B"].out == supply
    page = render_pages(doc, default_view(doc, kind="multi-line"))[0]
    assert _poles(page, "Q")[0] == len([c for c in info["Q"].inp if c != "PE"])


def test_busbar_split_shares_its_ways_evenly_among_its_sheets():
    """A busbar too long for one sheet: its ways shared out evenly among as many sheets as needed, not a last sheet
    with a few ways left over."""
    from uniwire.render.scene import Group, Text

    def refs(item):
        if isinstance(item, Group):
            return sum((refs(i) for i in item.items), [])
        return [item.text] if isinstance(item, Text) and item.text.startswith("-Q") else []

    doc = load({"views": [{"id": "m", "kind": "multi-line", "paper": "A3"}], "sources": [{"type": "grid", "children": [
        {"type": "board", "ref": "DB", "children": [
            {"type": "breaker", "ref": f"-Q{k}", "in_A": 16, "poles": "3P", "label": "Workshop machine feeder",
             "children": [{"type": "motor", "p_kW": 4}]} for k in range(1, 28)]}]}]})
    counts = [len(refs(p.root)) for p in render_pages(doc, doc.views[0])]
    assert len(counts) == 3 and sum(counts) == 27 and max(counts) - min(counts) <= 1  # not 13, 13 and 1


def test_motor_pe_lands_on_a_terminal_of_the_circle():
    """The PE of a round load ends on its outline (a PE terminal), never beside it nor along its body."""
    doc = load({"installation": {"earthing": "TN-S", "system": "3P+N", "un_V": 400},
                "sources": [{"type": "grid", "children": [{"type": "board", "id": "B", "children": [
                    {"type": "breaker", "id": "Q1", "poles": "3P", "children": [
                        {"type": "motor", "id": "M1", "phases": 3}]},
                    {"type": "breaker", "id": "Q2", "poles": "1P+N", "children": [
                        {"type": "motor", "id": "M2", "phases": 1}]},
                    {"type": "breaker", "id": "Q3", "poles": "3P+N", "children": [
                        {"type": "motor", "id": "M3", "phases": 3}]}]}]}],
                "views": [{"id": "ml", "kind": "multi-line"}]})
    pages = render_pages(doc, default_view(doc, kind="multi-line"))
    motors = [g for p in pages for g in _groups(p.root) if "ml-motor" in (g.cls or "")]
    assert len(motors) >= 2
    for m in motors:
        body = max((i for i in m.items if type(i).__name__ == "Circle"), key=lambda i: i.r)
        pe = next(g for g in _groups(m) if (g.attrs or {}).get("data-uw-cond") == "PE")
        seg = pe.items[-1]
        pts = seg.points if hasattr(seg, "points") else [seg.a, seg.b]
        (x1, y1), (x0, y0) = pts[0], pts[1]  # drawn from the terminal
        assert abs(((x1 - body.c[0]) ** 2 + (y1 - body.c[1]) ** 2) ** 0.5 - body.r) < 1e-6, m.id  # on the outline
        assert y1 < body.c[1] - body.r / 2, m.id  # on its upper part, not down beside the body at mid-height
        n = 20  # no point of the run inside the circle
        for k in range(n + 1):
            px, py = x0 + (x1 - x0) * k / n, y0 + (y1 - y0) * k / n
            assert ((px - body.c[0]) ** 2 + (py - body.c[1]) ** 2) ** 0.5 >= body.r - 1e-6, m.id
        assert any(type(i).__name__ == "Circle" and abs(i.c[0] - x1) < 1e-6 and abs(i.c[1] - y1) < 1e-6
                   for i in m.items), m.id  # the terminal mark


def test_class_ii_motor_has_no_pe_terminal():
    """The motor PE terminal is drawn only for a PE the motor actually has. Class II removes that conductor,
    so the landing added for a class I motor does not invent a terminal on a class II machine."""
    doc = load({"installation": {"earthing": "TN-S", "system": "3P+N", "un_V": 400}, "sources": [
        {"type": "grid", "children": [{"type": "board", "id": "B", "protection_class": "II", "pe_through": True,
                                       "children": [
            {"type": "breaker", "id": "Q1", "poles": "3P", "children": [
                {"type": "motor", "id": "M1", "phases": 3, "protection_class": "II"}]},
            {"type": "breaker", "id": "Q2", "poles": "3P", "children": [
                {"type": "motor", "id": "M2", "phases": 3}]}]}]}]})
    info = conductors(doc)
    assert "PE" in info["B"].inp and "PE" in info["B"].out  # the enclosure still carries the CPC
    assert "PE" not in info["M1"].inp
    assert "PE" in info["M2"].inp  # the class I motor beside it still has its terminal
    page = render_pages(doc, default_view(doc, kind="multi-line"))[0]
    motors = {g.id: g for g in _groups(page.root) if "ml-motor" in (g.cls or "")}
    assert not any((g.attrs or {}).get("data-uw-cond") == "PE" for g in _groups(motors["M1"]))
    assert any((g.attrs or {}).get("data-uw-cond") == "PE" for g in _groups(motors["M2"]))
