import pytest

from uniwire import check, load


def doc(children, system="1P+N", premises=None):
    inst = {"system": system, **({"premises": premises} if premises else {})}
    return load({"profiles": ["nfc15100"], "installation": inst,
                 "sources": [{"type": "grid", "children": children}]})


def rules_of(findings):
    return {f.rule for f in findings}


def test_section_vs_rating():
    d = doc([{"type": "rcd", "idn_mA": 30, "rcd_type": "A", "children": [
        {"type": "breaker", "in_A": 20, "cable": {"section_mm2": 1.5}, "children": [{"type": "socket", "points": 4}]}]}])
    assert "nfc15100.section" in rules_of(check(d))


def test_missing_30ma_and_type_a():
    d = doc([{"type": "breaker", "in_A": 20, "children": [{"type": "socket", "points": 4}]},
             {"type": "rcd", "idn_mA": 30, "rcd_type": "AC", "children": [
                 {"type": "breaker", "in_A": 20, "children": [{"type": "appliance", "kind": "washing_machine"}]}]}])
    r = rules_of(check(d))
    assert {"nfc15100.rcd-30mA", "nfc15100.rcd-type-A"} <= r


def test_points_and_rcd_circuit_count():
    breakers = [{"type": "breaker", "in_A": 16, "children": [{"type": "lighting", "points": 10}]} for _ in range(9)]
    d = doc([{"type": "rcd", "idn_mA": 30, "children": breakers}])
    r = rules_of(check(d))
    assert {"nfc15100.points", "nfc15100.rcd-circuits"} <= r


def test_core_rules_without_profile():
    d = load({"sources": [{"type": "grid", "children": [
        {"type": "breaker", "in_A": 16, "children": [{"type": "breaker", "in_A": 32}]},
        {"id": "TS", "type": "transfer_switch"}]}]})
    r = rules_of(check(d))
    assert {"core.rating-cascade", "core.transfer-source"} <= r



def test_battery_as_the_only_source_feeds_the_installation():
    d = load({"installation": {"system": "DC", "un_V": 24}, "sources": [
        {"type": "battery", "un_V": 24, "children": [{"type": "fuse", "in_A": 10, "children": [{"type": "load"}]}]}]})
    assert "core.terminal-node" not in rules_of(check(d))
    d = load({"sources": [{"type": "grid", "children": [{"type": "breaker", "in_A": 32, "children": [
        {"type": "battery", "children": [{"type": "load"}]}]}]}]})
    assert "core.terminal-node" in rules_of(check(d))  # below a device, it still feeds nothing



def test_profile_without_any_cable_size_says_cables_were_not_checked():
    feeders = [{"type": "breaker", "in_A": 32, "children": [{"type": "load"}]}]
    d = load({"profiles": ["iec60364"], "sources": [{"type": "grid", "children": feeders}]})
    assert "core.no-cables" in rules_of(check(d))
    feeders[0]["cable"] = {"cores": "3G", "section_mm2": 6}
    d = load({"profiles": ["iec60364"], "sources": [{"type": "grid", "children": feeders}]})
    assert "core.no-cables" not in rules_of(check(d))
    d = load({"sources": [{"type": "grid", "children": [{"type": "breaker", "in_A": 32}]}]})
    assert "core.no-cables" not in rules_of(check(d))  # no profile: core.no-profile says it already


# --- sources and NF C 15-100 rules ------- ----------------------------------------------

def test_nfc15100_rules_carry_source_and_confidence():
    from uniwire.rules import RULE_INFO
    names = {"nfc15100.section", "nfc15100.points", "nfc15100.lighting-rating", "nfc15100.rcd-30mA",
             "nfc15100.rcd-type-A", "nfc15100.rcd-circuits", "nfc15100.heating", "nfc15100.selectivity",
             "iec60364.iz"}
    assert names <= set(RULE_INFO)
    for info in RULE_INFO.values():
        assert info.source and info.confidence in ("high", "medium")
    d = doc([{"type": "rcd", "idn_mA": 30, "rcd_type": "A", "children": [
        {"type": "breaker", "in_A": 20, "cable": {"section_mm2": 1.5}, "children": [{"type": "socket", "points": 4}]}]}])
    f = next(f for f in check(d) if f.rule == "nfc15100.section")
    assert "NF C 15-100" in f.source


def test_sockets_on_1_5_mm2_and_heating_power():
    d = doc([{"type": "rcd", "idn_mA": 30, "rcd_type": "A", "children": [
        {"type": "breaker", "in_A": 16, "cable": {"section_mm2": 1.5}, "children": [{"type": "socket", "points": 9}]},
        {"type": "breaker", "in_A": 20, "cable": {"section_mm2": 2.5}, "children": [
            {"type": "heating", "p_kW": 3}, {"type": "heating", "p_kW": 2}]},
        {"type": "breaker", "in_A": 32, "cable": {"section_mm2": 6}, "children": [{"type": "heating", "p_kW": 7}]}]},
        {"type": "rcd", "idn_mA": 30, "rcd_type": "AC"}])
    fs = check(d)
    assert [f.rule for f in fs if f.rule == "nfc15100.points"] == ["nfc15100.points"]
    heat = [f for f in fs if f.rule == "nfc15100.heating"]
    assert len(heat) == 1 and "5 kW" in heat[0].message


def test_heating_power_counts_every_item():
    """p_kW is per item: three 1.25 kW heaters on 16 A are 3.75 kW, as one 3.75 kW heater would be."""
    def heat(children, in_a=16):
        d = doc([{"type": "rcd", "idn_mA": 30, "rcd_type": "A", "children": [
            {"type": "breaker", "in_A": in_a, "cable": {"section_mm2": 2.5}, "children": children}]},
            {"type": "rcd", "idn_mA": 30, "rcd_type": "A"}])
        return [f.message for f in check(d) if f.rule == "nfc15100.heating"]
    assert heat([{"type": "heating", "p_kW": 3.75}]) and "3.75 kW" in heat([{"type": "heating", "p_kW": 1.25, "count": 3}])[0]
    assert heat([{"type": "heating", "p_kW": 1.1, "count": 3}]) == []  # 3.3 kW on 16 A: within the limit


def test_dedicated_circuits_and_ev():
    d = doc([{"type": "rcd", "idn_mA": 30, "rcd_type": "A", "children": [
        {"type": "breaker", "in_A": 20, "cable": {"section_mm2": 2.5}, "children": [
            {"type": "appliance", "kind": "washing_machine"}, {"type": "socket", "points": 2}]},
        {"type": "breaker", "in_A": 20, "children": [{"type": "heating", "p_kW": 2}, {"type": "lighting", "points": 1}]}]},
        {"type": "rcd", "idn_mA": 30, "rcd_type": "A", "poles": "4P", "children": [
            {"type": "breaker", "in_A": 16, "poles": "3P+N", "children": [{"type": "ev_charger", "mode": "2"}]},
            {"type": "breaker", "in_A": 32, "children": [{"type": "ev_charger", "mode": "3"}]}]}])
    fs = check(d)
    ded = [f for f in fs if f.rule == "nfc15100.dedicated-circuit"]
    assert len(ded) == 2
    ev = {f.level for f in fs if f.rule == "nfc15100.ev-rcd"}
    assert ev == {"error", "info"}


def test_rcd_type_washing_machine_and_rcd_count():
    d = doc([{"type": "rcd", "idn_mA": 30, "rcd_type": "AC", "children": [
        {"type": "breaker", "in_A": 20, "children": [{"type": "appliance", "kind": "washing_machine"}]}]}])
    r = rules_of(check(d))
    assert {"nfc15100.rcd-type-A", "nfc15100.rcd-count"} <= r
    # the dryer is not among the uses that need a type A RCD (table 10-1G rule 2)
    d = doc([{"type": "rcd", "idn_mA": 30, "rcd_type": "AC", "children": [
        {"type": "breaker", "in_A": 20, "children": [{"type": "appliance", "kind": "dryer"}]}]}])
    assert "nfc15100.rcd-type-A" not in rules_of(check(d))


# --- profil iec60364 ------------------------------------------------------------------------

def iz_doc(cable, in_A, poles="1P+N"):
    return load({"profiles": ["iec60364"], "installation": {"system": "1P+N"},
                 "sources": [{"type": "grid", "children": [
                     {"type": "breaker", "in_A": in_A, "poles": poles, "cable": cable,
                      "children": [{"type": "load"}]}]}]})


def test_iz_rule():
    from uniwire.rules.iec60364 import lookup_iz
    cable = {"section_mm2": 2.5, "material": "Cu", "insulation": "PVC", "install": "B1"}
    assert 23 < lookup_iz("Cu", "PVC", "B1", 2, 2.5) < 24  # at 30 °C; 20.6 A at 40 °C, without ambient_C
    assert not [f for f in check(iz_doc(cable, 20)) if f.rule == "iec60364.iz"]
    fs = [f for f in check(iz_doc(cable, 25)) if f.rule == "iec60364.iz"]
    assert len(fs) == 1 and fs[0].level == "warning" and "IEC 60364-5-52" in fs[0].source
    # three-phase: 3 loaded conductors, lower Iz (B1, 3x PVC, 2.5 mm² at 40 °C: 18 A)
    fs = [f for f in check(iz_doc(cable, 20, "3P+N")) if f.rule == "iec60364.iz"]
    assert fs and "18" in fs[0].message
    # PR = XLPE; cables in parallel
    big = {"section_mm2": 95, "material": "Cu", "insulation": "PR", "install": "E", "parallel": 2}
    assert not [f for f in check(iz_doc(big, 500, "4P")) if f.level != "info" and f.rule == "iec60364.iz"]
    # incomplete: the rule does not apply; unknown installation method: info
    assert not [f for f in check(iz_doc({"section_mm2": 2.5}, 63)) if f.rule == "iec60364.iz"]
    odd = dict(cable, install="Z9")
    assert {f.level for f in check(iz_doc(odd, 20)) if f.rule == "iec60364.iz"} == {"info"}


def test_iz_formulas_keep_the_order_of_the_tables():
    """Larger sections carry more, aluminium less than copper, XLPE more than PVC, 3 loaded conductors less than 2,
    a cable in the air on a wall more than one in conduit in an insulating wall; combinations the tables do not give
    (single-core cables in free air below 25 mm²) have no value."""
    from uniwire.rules.iec60364 import lookup_iz
    sections = (1.5, 2.5, 4, 6, 10, 16, 20, 25, 35, 50, 70, 95, 120, 150, 185, 240, 300)
    for m in ("A1", "A2", "B1", "B2", "C", "D1", "D2", "E"):
        for ins in ("PVC", "XLPE"):
            for n in (2, 3):
                cu = [lookup_iz("Cu", ins, m, n, s) for s in sections]
                assert all(a < b for a, b in zip(cu, cu[1:])), (m, ins, n)
                assert lookup_iz("Al", ins, m, n, 50) < lookup_iz("Cu", ins, m, n, 50)
                assert lookup_iz("Cu", "XLPE", m, n, 50) > lookup_iz("Cu", "PVC", m, n, 50)
            assert lookup_iz("Cu", ins, m, 3, 10) < lookup_iz("Cu", ins, m, 2, 10)
    assert lookup_iz("Cu", "PVC", "A1", 2, 10) < lookup_iz("Cu", "PVC", "C", 2, 10)
    assert lookup_iz("Cu", "PVC", "F", 2, 1.5) is None and lookup_iz("Cu", "PVC", "F", 2, 25) is not None
    assert lookup_iz("Cu", "PVC", "C", 2, 400) is None


def test_iz_temperature_factor_follows_the_heating_of_the_conductor():
    from uniwire.rules.iec60364 import temperature_factor as k
    assert k("PVC", 30, False) == 1 and k("XLPE", 20, True) == 1
    assert round(k("PVC", 40, False), 2) == 0.87 and round(k("XLPE", 40, False), 2) == 0.91
    assert k("PVC", 0, False) == k("PVC", 10, False)  # colder than the tables: taken as 10 °C
    assert k("PVC", 61, False) is None and k("XLPE", 80, False) is not None


def test_iz_reads_the_ambient_temperature_and_the_iec_names_d1_d2():
    cable = {"section_mm2": 2.5, "material": "Cu", "insulation": "PVC", "install": "B1"}  # 23.8 A at 30 °C

    def iz_findings(c, in_A=23):
        return [f for f in check(iz_doc(c, in_A)) if f.rule == "iec60364.iz"]
    fs = iz_findings(cable)  # no ambient_C: 40 °C, and the message says so
    assert len(fs) == 1 and fs[0].level == "warning" and "ambient_C" in fs[0].message
    assert not iz_findings(dict(cable, ambient_C=30))
    fs = iz_findings(dict(cable, ambient_C=35))  # 22.3 A at 35 °C
    assert len(fs) == 1 and fs[0].level == "warning" and "35 °C" in fs[0].message and "ambient_C" not in fs[0].message
    fs = iz_findings(dict(cable, ambient_C=65))  # hotter than the tables: not checked, and said
    assert [f.level for f in fs] == ["info"] and "65" in fs[0].message
    duct = iz_findings(dict(cable, install="D-duct"), 32)
    assert [f.message for f in iz_findings(dict(cable, install="D1"), 32)] == [f.message for f in duct]
    assert duct and "20 °C" in duct[0].message  # in the ground: 20 °C without ambient_C
    assert not [f for f in iz_findings(dict(cable, install="D2"), 32) if "not covered" in f.message]


def test_iz_grouping_soil_and_harmonic_factors():
    """Formulas never above the factors of IEC 60364-5-52: fewer circuits, wider spacing, a cooler soil or fewer
    harmonics never lower Iz; beyond their range, Iz is not checked and said."""
    from uniwire.model import Cable
    from uniwire.rules.iec60364 import grouping_factor, harmonic_factor, soil_factor

    def g(method="C", **kw):
        return grouping_factor(Cable(**kw), method)
    assert g() == g(grouped=1) == 1 and g(grouped=1, arrangement="ceiling") < 1
    for arr in ("bunched", "single_layer", "ceiling", "perforated_tray", "ladder"):
        f = [g(grouped=n, arrangement=arr) for n in range(1, 21)]
        assert all(a >= b for a, b in zip(f, f[1:])) and 0.3 < f[-1] < 1, arr
    assert g(grouped=4, arrangement="bunched") < g(grouped=4, arrangement="ladder")
    assert g(grouped=21) is None
    stacked = [g(grouped=4, arrangement="ladder", supports=s) for s in (1, 2, 3)]
    assert stacked[0] > stacked[1] > stacked[2] and g(grouped=4, arrangement="ladder", supports=4) is None
    for m in ("D1", "D2"):
        by_spacing = [g(m, grouped=4, spacing_m=d) for d in (0, 0.125, 0.25, 0.5, 1)]
        assert all(a <= b for a, b in zip(by_spacing, by_spacing[1:])) and by_spacing[0] < 0.8, m
        assert g(m, grouped=7) is None
    assert g("D1", grouped=3, cores="3x(1x95)") < g("D1", grouped=3, cores="4G")  # single cores, one duct each

    def s(m, rho):
        return soil_factor(Cable(soil_resistivity_K_m_W=rho), m)
    for m in ("D1", "D2"):
        f = [s(m, r) for r in (0.5, 0.7, 1, 1.5, 2, 2.5, 3)]
        assert all(a > b for a, b in zip(f, f[1:])) and f[5] == 1, m
        assert s(m, 0.2) == s(m, 0.5) and s(m, 3.5) is None
    assert s("D2", 1) > s("D1", 1) > 1 and s("C", 1) == 1  # in the air, no effect

    def h(pct, neutral=True, **kw):
        return harmonic_factor(Cable(third_harmonic_pct=pct, section_mm2=50, **kw), neutral)
    assert h(0) == h(30, neutral=False) == 1 and h(30) == 0.85 and h(50) == 0.7 and h(55) is None
    assert h(15, neutral_section_mm2=25) < h(15) and h(20, neutral_section_mm2=25) is None

    cable = {"section_mm2": 6, "material": "Cu", "insulation": "PVC", "install": "C", "ambient_C": 30}  # 41 A

    def iz_findings(c, in_A=32, poles="1P+N"):
        return [f for f in check(iz_doc(c, in_A, poles)) if f.rule == "iec60364.iz"]
    assert not iz_findings(cable)
    fs = iz_findings(dict(cable, grouped=4))  # bunched: 0.64
    assert [f.level for f in fs] == ["warning"] and "×0.64" in fs[0].message
    assert not iz_findings(dict(cable, grouped=4, arrangement="single_layer"), 25)
    assert [f.level for f in iz_findings(dict(cable, grouped=30))] == ["info"]
    assert not iz_findings(cable, 40, "3P+N")  # 3 loaded conductors: 41 A
    fs = iz_findings(dict(cable, third_harmonic_pct=40), 40, "3P+N")  # x0.78
    assert [f.level for f in fs] == ["warning"] and "40 %" in fs[0].message
    assert not iz_findings(dict(cable, third_harmonic_pct=40), 40, "3P")  # no neutral: no harmonic current in it


def test_iz_profile_not_active_by_default():
    d = load({"sources": [{"type": "grid", "children": [{"type": "breaker", "in_A": 63, "cable": {
        "section_mm2": 1.5, "material": "Cu", "insulation": "PVC", "install": "C"}}]}]})
    assert not [f for f in check(d) if f.rule == "iec60364.iz"]


def test_rating_cascade_stops_at_voltage_converter():
    from uniwire import check, load
    doc = load({"uniwire": "1.0.0-draft", "sources": [{"type": "grid", "children": [
        {"type": "breaker", "id": "QA", "in_A": 20, "children": [
            {"type": "power_supply", "u1_V": 230, "u2_V": 48, "output": "DC", "children": [
                {"type": "breaker", "id": "QD", "in_A": 63}]}]},
        {"type": "breaker", "id": "QB", "in_A": 20, "children": [{"type": "breaker", "id": "QC", "in_A": 32}]}]}]})
    ids = {f.node for f in check(doc) if f.rule == "core.rating-cascade"}
    assert ids == {"QC"}


def test_bom_ignores_pv_module_count():
    from uniwire import load
    from uniwire.bom import bom
    doc = load({"uniwire": "1.0.0-draft", "sources": [{"type": "pv_array", "modules": 12,
                                                  "product": {"manufacturer": "X", "part_number": "PV-400"}}]})
    assert [r["part_number"] for r in bom(doc)] == ["PV-400"]


def test_iz_uses_nearest_protection_motor_starter_and_overload_relay():
    cable = {"section_mm2": 4, "material": "Cu", "insulation": "XLPE", "install": "C"}
    d = load({"profiles": ["iec60364"], "installation": {"system": "3P+N"},
              "sources": [{"type": "grid", "children": [
                  {"type": "breaker", "in_A": 250, "poles": "3P", "children": [
                      {"type": "motor_starter", "in_A": 32, "poles": "3P", "cable": cable,
                       "children": [{"type": "motor"}]},
                      {"type": "contactor", "children": [
                          {"type": "thermal_relay", "range_A": "28-40", "setting_A": 29,
                           "children": [{"type": "motor", "cable": cable}]}]},
                      {"type": "thermal_relay", "range_A": "28-40",
                       "children": [{"type": "motor", "cable": cable}]}]}]}]})
    fs = [f for f in check(d) if f.rule == "iec60364.iz" and f.level == "warning"]
    # starter 32 A and relay set at 29 A are within Iz; a relay range up to 40 A is not
    assert len(fs) == 1 and "40" in fs[0].message


# --- key interlocks ('locks' + 'interlocks') ---------------------------------------------

def _two_bus(feeder_state="closed", link_open=True, interlocks=None, extra_link=None):
    """Feeder -QF selectable between busbars W1 / W2 by removable links (lock 'PA')."""
    links = [{"kind": "infeed", "from": "W2", "to": "QF", "normally_open": link_open,
              "device": {"type": "disconnector", "ref": "-X2", "normal_state": "open" if link_open else "closed",
                         "locks": ["PA"]}}]
    if extra_link:
        links.append(extra_link)
    return load({"sources": [
        {"type": "grid", "children": [{"id": "W1", "type": "busbar", "children": [
            {"type": "disconnector", "id": "X1", "ref": "-X1", "normal_state": feeder_state, "locks": ["PA"],
             "children": [{"id": "QF", "type": "breaker", "in_A": 63}]},
            {"type": "breaker", "in_A": 16}]}]},
        {"type": "grid", "children": [{"id": "W2", "type": "busbar", "children": [
            {"type": "breaker", "in_A": 16}, {"type": "breaker", "in_A": 16}]}]}],
        "links": links, "interlocks": interlocks or []})


def _interlock(doc):
    return [f for f in check(doc) if f.rule == "core.interlock"]


def test_interlock_removable_links_one_of_two():
    assert _interlock(_two_bus()) == []
    assert _interlock(_two_bus(interlocks=[{"key": "PA", "kind": "removable_link"}])) == []
    both = _interlock(_two_bus(link_open=False))
    assert [f.level for f in both] == ["error"] and "X1" in both[0].message
    # the link's own 'locks' and normally_open count the same way
    d = _two_bus(feeder_state="open", link_open=True,
                 extra_link={"kind": "infeed", "from": "W2", "to": "QF", "locks": ["PA"]})
    assert _interlock(d) == []


def _two_of_three(tie_state):
    return load({"sources": [
        {"type": "transformer", "children": [{"id": "QA", "type": "breaker", "locks": ["K1"], "children": [
            {"id": "WA", "type": "busbar", "children": [{"type": "load"}, {"type": "load"}]}]}]},
        {"type": "transformer", "children": [{"id": "QB", "type": "breaker", "locks": ["K1"], "children": [
            {"id": "WB", "type": "busbar", "children": [{"type": "load"}, {"type": "load"}]}]}]}],
        "links": [{"kind": "tie", "from": "WA", "to": "WB",
                   "device": {"id": "QT", "type": "breaker", "normal_state": tie_state, "locks": ["K1"]}}],
        "interlocks": [{"key": "K1", "keys": 2, "kind": "trapped_key"}]})


def test_interlock_two_of_three():
    assert _interlock(_two_of_three("open")) == []
    f = _interlock(_two_of_three("closed"))
    assert [x.level for x in f] == ["error"] and "QT" in f[0].message


def test_interlock_lone_lock_and_unused_declaration():
    d = load({"sources": [{"type": "grid", "children": [
        {"id": "Q1", "type": "breaker", "locks": ["K9"]}, {"type": "breaker"}]}],
        "interlocks": [{"key": "K7"}]})
    f = {(x.level, x.node) for x in _interlock(d)}
    assert f == {("warning", "Q1"), ("warning", None)}


def test_interlock_messages_in_french(monkeypatch):
    monkeypatch.setenv("UNIWIRE_LANG", "fr")
    f = _interlock(_two_bus(link_open=False))
    assert "verrouillage" in f[0].message


def test_nfc15100_premises():
    """Outside dwellings: only the general NF C 15-100 rules; the residential cable table is a warning."""
    children = [
        {"type": "breaker", "in_A": 20, "children": [{"type": "socket", "points": 4}]},  # no 30 mA: all premises
        {"type": "breaker", "in_A": 16, "children": [{"type": "lighting", "points": 12}]},  # 7-771 only
        {"type": "rcd", "idn_mA": 30, "rcd_type": "AC", "children": [
            {"type": "breaker", "in_A": 25, "cable": {"section_mm2": 2.5},
             "children": [{"type": "appliance", "kind": "washing_machine"}, {"type": "lighting"}]}]}]
    home = check(doc(children))
    shop = check(doc(children, premises="commercial"))
    assert {"nfc15100.rcd-30mA", "nfc15100.points", "nfc15100.rcd-type-A", "nfc15100.dedicated-circuit",
            "nfc15100.section"} <= rules_of(home)
    assert rules_of(shop) & {"nfc15100.points", "nfc15100.rcd-type-A", "nfc15100.dedicated-circuit",
                             "nfc15100.rcd-count", "nfc15100.heating", "nfc15100.rcd-circuits"} == set()
    assert any(f.rule == "nfc15100.rcd-30mA" for f in shop)  # socket-outlets: 30 mA in all premises
    section = [f for f in shop if f.rule == "nfc15100.section"]
    assert len(section) == 1 and section[0].level == "warning" and "5-52" in section[0].message
    assert [f.level for f in home if f.rule == "nfc15100.section"] == ["error"]


def test_check_scope_premises():
    from uniwire.llm import tools

    base = {"profiles": ["nfc15100"], "sources": [{"type": "grid", "children": []}]}
    assert "part 7-771) were applied (installation.premises not set" in tools.check(base)["scope"]
    shop = tools.check({**base, "installation": {"premises": "commercial"}})["scope"]
    assert "premises 'commercial': only the general rules" in shop and "ERP" in shop
    assert "7-771" not in tools.check({**base, "profiles": ["iec60364"]})["scope"]


# --- nfc15100: part 10-1 (amendment A5) ----------------------------------------------------------
def _rcd(children, rtype="A", in_a=40, **kw):
    return {"type": "rcd", "idn_mA": 30, "rcd_type": rtype, "in_A": in_a, **kw, "children": children}


def _circuit(in_a, load, section=None, poles="1P+N", **kw):
    b = {"type": "breaker", "in_A": in_a, "poles": poles, **kw, "children": [load]}
    if section:
        b["cable"] = {"section_mm2": section}
    return b


def test_30ma_and_rcd_count_in_three_phase_dwellings():
    d = doc([_circuit(16, {"type": "lighting", "points": 2}, 1.5)], system="3P+N")
    r = rules_of(check(d))
    assert "nfc15100.rcd-30mA" in r  # no longer single-phase only
    d = doc([_rcd([_circuit(16, {"type": "lighting", "points": 2}, 1.5)])], system="3P+N")
    assert {f.level for f in check(d) if f.rule == "nfc15100.rcd-count"} == {"error"}


def test_points_added_up_per_circuit():
    d = doc([_rcd([{"type": "breaker", "in_A": 16, "poles": "1P+N", "cable": {"section_mm2": 1.5}, "children": [
        {"type": "lighting", "points": 5}, {"type": "lighting", "points": 4}]}]),
        _rcd([_circuit(16, {"type": "lighting", "points": 1}, 1.5)], rtype="AC")])
    assert "nfc15100.points" in rules_of(check(d))  # 9 points on one circuit


def test_circuits_per_rcd_counted_through_a_comb():
    comb = {"type": "busbar", "children": [_circuit(16, {"type": "lighting", "points": 1}, 1.5) for _ in range(9)]}
    d = doc([_rcd([comb]), _rcd([], rtype="AC")])
    assert "nfc15100.rcd-circuits" in rules_of(check(d))


def test_dedicated_circuit_sections_and_ratings():
    d = doc([_rcd([_circuit(20, {"type": "appliance", "kind": "washing_machine"}, 1.5),
                   _circuit(40, {"type": "cooking", "kind": "hob"}, 10)]), _rcd([], rtype="AC")])
    msgs = [f for f in check(d) if f.rule == "nfc15100.circuit-section"]
    assert len(msgs) == 2  # 1.5 mm² washing machine, 40 A hob
    d = doc([_rcd([_circuit(20, {"type": "cooking", "kind": "hob"}, 2.5, poles="3P+N")]), _rcd([], rtype="AC")],
            system="3P+N")
    assert "nfc15100.circuit-section" not in rules_of(check(d))  # three-phase cooking: 2.5 mm², 20 A


def test_lighting_and_sockets_spread_over_two_rcds():
    one = doc([_rcd([_circuit(16, {"type": "lighting", "points": 2}, 1.5),
                     _circuit(16, {"type": "lighting", "points": 2}, 1.5)]), _rcd([], rtype="AC")])
    assert "nfc15100.rcd-spread" in rules_of(check(one))
    two = doc([_rcd([_circuit(16, {"type": "lighting", "points": 2}, 1.5)]),
               _rcd([_circuit(16, {"type": "lighting", "points": 2}, 1.5)], rtype="AC")])
    assert "nfc15100.rcd-spread" not in rules_of(check(two))


def test_rcd_rating_from_its_circuits():
    heavy = [_circuit(32, {"type": "heating", "p_kW": 5}, 6), _circuit(32, {"type": "heating", "p_kW": 5}, 6)]
    d = doc([_rcd(heavy, in_a=40), _rcd([], rtype="AC")])
    assert {f.level for f in check(d) if f.rule == "nfc15100.rcd-rating"} == {"warning"}  # 64 A > 40 A


def test_spd_at_the_origin_not_behind_30ma():
    d = doc([_rcd([{"type": "spd"}, _circuit(16, {"type": "lighting", "points": 2}, 1.5)]), _rcd([], rtype="AC")])
    assert "nfc15100.spd-rcd" in rules_of(check(d))


def test_service_breaker_rcd_and_selectivity():
    agcp = {"type": "main_breaker", "in_A": 45, "idn_mA": 650, "idn_range_mA": "30-1000", "children": [
        _rcd([_circuit(16, {"type": "lighting", "points": 2}, 1.5)]), _rcd([], rtype="AC")]}
    fs = check(doc([agcp]))
    assert "nfc15100.agcp-rcd" in rules_of(fs)
    assert {f.level for f in fs if f.rule == "nfc15100.selectivity"} == {"error"}  # dwelling: error


def test_earth_resistance_in_tt():
    def d(r):
        return load({"profiles": ["nfc15100"], "installation": {"earthing": "TT", "earth_resistance_ohm": r},
                     "sources": [{"type": "grid", "children": [{"type": "main_breaker", "in_A": 45, "idn_mA": 500,
                                                                "selective": True}]}]})
    assert "nfc15100.earth-resistance" in rules_of(check(d(150)))  # 150 Ω × 0.5 A = 75 V
    assert "nfc15100.earth-resistance" not in rules_of(check(d(80)))


def test_neutral_pole_and_supply_section():
    d = doc([{"type": "main_breaker", "in_A": 60, "idn_mA": 500, "selective": True, "children": [
        {"type": "board", "cable": {"section_mm2": 10}, "children": [
            _rcd([_circuit(16, {"type": "lighting", "points": 2}, 1.5, poles="1P")]), _rcd([], rtype="AC")]}]}])
    r = rules_of(check(d))
    assert {"nfc15100.neutral-pole", "nfc15100.supply-section"} <= r  # 60 A needs 16 mm²


def test_control_scope():
    def d(*children):
        return load({"sources": [{"type": "grid", "children": [{"type": "breaker", "in_A": 2, "children": [
            {"type": "power_supply", "u2_V": 24, "children": list(children)}]}]}]})

    coil = {"type": "contactor", "ref": "-KA1"}  # a relay coil fed by the 24 V supply, switching nothing
    lamp = {"type": "load", "ref": "-HL1", "label": "fault"}
    stop = {"type": "load", "label": "Emergency stop"}
    plural = {"type": "load", "label": "Bobines et voyants"}
    for c in (coil, lamp, stop, plural):
        fs = [f for f in check(d(c)) if f.rule == "core.scope"]
        assert len(fs) == 1 and fs[0].level == "info"
    assert len([f for f in check(d(coil, lamp, stop)) if f.rule == "core.scope"]) == 1  # said once
    # power devices are not control: a contactor switching a load, a load shedding link, a DC load
    shed = load({"sources": [{"type": "grid", "children": [
        {"type": "controller", "id": "PDL", "function": "load shedder"},
        {"type": "contactor", "id": "KM1", "ref": "-KM1", "children": [{"type": "water_heater"}]}]}],
        "links": [{"kind": "control", "from": "PDL", "to": "KM1"}]})
    assert "core.scope" not in rules_of(check(shed))
    assert "core.scope" not in rules_of(check(d({"type": "contactor", "children": [{"type": "load"}]},
                                                {"type": "load", "ref": "-E1", "label": "router"})))


def test_control_scope_controllers():
    def scope(doc):
        return [f for f in check(load(doc)) if f.rule == "core.scope"]

    def psu(*children):
        return {"sources": [{"type": "grid", "children": [{"type": "breaker", "in_A": 2, "children": [
            {"type": "power_supply", "u2_V": 12, "children": list(children)}]}]}]}

    # control devices entered as controllers on a control supply: a relay switching a door lock, a folio-numbered relay
    assert scope(psu({"type": "controller", "label": "Relay board", "children": [{"type": "load", "label": "Door lock"}]}))
    assert scope(psu({"type": "controller", "ref": "-21K4"}))
    # one controller per input or output of a building controller, outside the tree
    points = [{"type": "controller", "id": f"P{i}", "function": f} for i, f in enumerate(("DI", "AO"))]
    assert scope({"sources": [{"type": "grid"}], "devices": points})
    # a time switch, a twilight switch or an emergency stop on a board belong to the distribution
    board = {"sources": [{"type": "grid", "children": [{"type": "board", "children": [
        {"type": "controller", "ref": "-K1", "label": "Time switch", "function": "time_switch"},
        {"type": "controller", "ref": "-B2", "label": "Twilight switch"},
        {"type": "controller", "ref": "-S0", "label": "Emergency stop"}]}]}]}
    assert not scope(board)


def test_main_breaker_symbol_follows_rcd():
    from uniwire.symbols import symbol_for

    def texts(**kw):
        node = load({"sources": [{"type": "grid", "children": [{"type": "main_breaker", "id": "Q0", **kw}]}]})
        return [i.text for i in symbol_for(node.sources[0].children[0]).items if hasattr(i, "text")]

    assert "IΔ" in texts(idn_mA=500)
    assert "IΔ" not in texts(in_A=45)  # no sensitivity: a plain circuit breaker


def _class_ii(node, links=None):
    data = {"installation": {"earthing": "TN-S", "system": "1P+N"}, "sources": [
        {"type": "grid", "children": [{"type": "board", "id": "B", "children": [node]}]}]}
    if links:
        data["links"] = links
    return load(data)


def test_class_ii_is_not_flagged_for_a_missing_pe_and_is_when_one_is_wired():
    clean = _class_ii({"type": "heating", "id": "Z", "ref": "-E1", "protection_class": "II",
                       "cable": {"cores": "2x", "conductors": "L1, N"}})
    assert "core.pe-on-class-ii" not in rules_of(check(clean))
    stated = _class_ii({"type": "heating", "id": "Z", "ref": "-E1", "protection_class": "II",
                        "cable": {"cores": "3G", "conductors": "L1, N, PE", "pe_section_mm2": 1.5}})
    hit = [f for f in check(stated) if f.rule == "core.pe-on-class-ii"]
    assert len(hit) == 1 and hit[0].level == "info" and hit[0].node == "Z"
    assert "cores 3G" in hit[0].message and "conductors PE" in hit[0].message and "pe_section_mm2" in hit[0].message
    linked = _class_ii({"type": "controller", "id": "K", "protection_class": "III", "symbol_text": "CTRL"},
                       [{"kind": "earth", "from": "B", "to": "K"}])
    earth = [f for f in check(linked) if f.rule == "core.pe-on-class-ii"]
    assert len(earth) == 1 and "earth link" in earth[0].message and "III" in earth[0].message
    # a PEN is the neutral, not a protective terminal
    pen = load({"installation": {"earthing": "TN-C", "system": "1P+N"}, "sources": [
        {"type": "grid", "children": [{"type": "load", "id": "L", "protection_class": "II",
                                       "cable": {"cores": "2x", "conductors": "L1, PEN", "pen": True}}]}]})
    assert "core.pe-on-class-ii" not in rules_of(check(pen))


def test_class_ii_on_an_earth_terminal_is_a_warning():
    """An earth electrode or a PE bar is the protective-earth terminal, so it cannot be class II or III."""

    def warnings(node):
        doc = load({"installation": {"earthing": "TN-S", "system": "1P+N"}, "sources": [
            {"type": "grid", "children": [{"type": "board", "id": "B", "children": [node]}]}]})
        return [f for f in check(doc) if f.rule == "core.class-ii-on-earth"]

    bar = warnings({"type": "earth_bar", "id": "PE1", "ref": "-PE", "kind": "pe_bar", "protection_class": "II"})
    assert len(bar) == 1
    assert bar[0].level == "warning" and bar[0].node == "PE1"
    assert "-PE" in bar[0].message and "II" in bar[0].message and "IEC 61140" in bar[0].message
    electrode = warnings({"type": "earth", "id": "E", "ref": "-E", "protection_class": "III"})
    assert len(electrode) == 1 and electrode[0].level == "warning" and electrode[0].node == "E"
    assert "III" in electrode[0].message
    assert warnings({"type": "earth_bar", "id": "PE1", "kind": "pe_bar", "protection_class": "I"}) == []
    assert warnings({"type": "earth", "id": "E"}) == []


def test_class_ii_enclosure_finding_says_the_pe_still_passes(monkeypatch):
    bare = load({"installation": {"earthing": "TN-S", "system": "1P+N"}, "sources": [
        {"type": "grid", "children": [
            {"type": "board", "id": "CU", "ref": "CU1", "kind": "enclosure", "protection_class": "II",
             "cable": {"designation": "6242Y", "cores": "2x"}, "children": [
                {"type": "socket", "id": "S"}]}]}]})
    assert [f for f in check(bare) if f.rule == "core.class-ii-enclosure"] == []
    wired = [f for f in check(bare) if f.rule == "core.pe-on-class-ii"]
    assert len(wired) == 1 and wired[0].node == "CU" and "6242Y" in wired[0].message
    doc = load({"installation": {"earthing": "TN-S", "system": "1P+N"}, "sources": [
        {"type": "grid", "children": [
            {"type": "board", "id": "CU", "ref": "CU1", "kind": "enclosure", "protection_class": "II",
             "pe_through": True, "cable": {"designation": "6242Y", "cores": "2x"}, "children": [
                {"type": "socket", "id": "S"}]}]}]})
    found = [f for f in check(doc) if f.rule == "core.class-ii-enclosure"]
    assert len(found) == 1 and found[0].level == "info" and found[0].node == "CU"
    assert "CU1" in found[0].message and "II" in found[0].message and "pe_through" in found[0].message
    assert "core.pe-on-class-ii" not in rules_of(check(doc))
    monkeypatch.setenv("UNIWIRE_LANG", "fr")
    found = [f for f in check(doc) if f.rule == "core.class-ii-enclosure"]
    assert "enveloppe" in found[0].message and "CU1" in found[0].message


@pytest.mark.parametrize("text", [
    "6242Y", "6243Y twin and earth", "6241YH", "T&E", "twin and earth", "twin & earth",
    "3C+E", "2C+E", "2x1.5+E", "x1.5+E", "3-core and earth", "CPC", "+CPC",
])
def test_uk_cable_text_states_a_protective_conductor(text):
    node = {"type": "heating", "id": "Z", "ref": "-E1", "protection_class": "II",
            "cable": {"designation": text, "cores": "2x"}}
    doc = load({"installation": {"earthing": "TN-S", "system": "1P+N"}, "sources": [
        {"type": "grid", "children": [{"type": "board", "id": "B", "children": [node]}]}]})
    found = [f for f in check(doc) if f.rule == "core.pe-on-class-ii"]
    assert len(found) == 1 and found[0].level == "info" and text.split()[0] in found[0].message


@pytest.mark.parametrize("text", [
    "2182Y flex",  # 2-core flex, no CPC
    "3182Y",  # 2-core ordinary flex, no CPC
    "3183Y",  # 3-core flex: the third core is not necessarily earth, so the number alone is not a PE
    "6491X singles",
    "2x0.75 L and N",
])
def test_flex_reference_numbers_do_not_state_a_protective_conductor(text):
    node = {"type": "heating", "id": "Z", "ref": "-E1", "protection_class": "II",
            "cable": {"designation": text, "cores": "2x", "conductors": "L1, N"}}
    doc = load({"installation": {"earthing": "TN-S", "system": "1P+N"}, "sources": [
        {"type": "grid", "children": [{"type": "board", "id": "B", "children": [node]}]}]})
    assert "core.pe-on-class-ii" not in rules_of(check(doc))


def test_cores_field_with_an_explicit_earth_states_a_pe():
    node = {"type": "heating", "id": "Z", "protection_class": "II", "cable": {"cores": "2x1.5+E"}}
    doc = load({"installation": {"earthing": "TN-S", "system": "1P+N"}, "sources": [
        {"type": "grid", "children": [{"type": "board", "children": [node]}]}]})
    found = [f for f in check(doc) if f.rule == "core.pe-on-class-ii"]
    assert len(found) == 1 and "2x1.5+E" in found[0].message


def test_class_ii_earth_warning_in_french(monkeypatch):
    monkeypatch.setenv("UNIWIRE_LANG", "fr")
    doc = load({"sources": [{"type": "grid", "children": [
        {"type": "earth", "id": "E", "ref": "-E", "protection_class": "II"}]}]})
    found = [f for f in check(doc) if f.rule == "core.class-ii-on-earth"]
    assert len(found) == 1 and found[0].level == "warning"
    assert "borne de terre" in found[0].message and "-E" in found[0].message


def test_no_profile_said_so():
    base = {"sources": [{"type": "grid", "children": [{"type": "breaker", "in_A": 16, "children": [{"type": "load"}]}]}]}
    f = [x for x in check(load(base)) if x.rule == "core.no-profile"]
    assert len(f) == 1 and f[0].level == "info" and "'iec60364'" in f[0].message
    us = [x for x in check(load({**base, "installation": {"standard": "NEC 2023"}})) if x.rule == "core.no-profile"]
    assert "no rule profile covers NEC 2023" in us[0].message and "'iec60364'" not in us[0].message
    assert "core.no-profile" not in rules_of(check(load({**base, "profiles": ["iec60364"]})))


def test_iz_estimated_when_the_cable_is_incomplete():
    # section only: copper, PVC, the most favourable method in air at 30 °C (1.5 mm², 2 loaded: 21.8 A)
    fs = [f for f in check(iz_doc({"section_mm2": 1.5}, 25)) if f.rule == "iec60364.iz-estimate"]
    assert [f.level for f in fs] == ["warning", "info"] and "21.8" in fs[0].message
    fs = [f for f in check(iz_doc({"section_mm2": 1.5}, 16)) if f.rule == "iec60364.iz-estimate"]
    assert [f.level for f in fs] == ["info"]  # within the estimate: still said to be estimated only
    # a stated method is used (A1, PVC, 2 loaded: 14.3 A)
    fs = [f for f in check(iz_doc({"section_mm2": 1.5, "install": "A1"}, 16)) if f.level == "warning"]
    assert [f.rule for f in fs] == ["iec60364.iz-estimate"] and "14.3" in fs[0].message
    # a complete cable is checked exactly, not estimated
    full = {"section_mm2": 2.5, "material": "Cu", "insulation": "PVC", "install": "B1"}
    assert not [f for f in check(iz_doc(full, 20)) if f.rule == "iec60364.iz-estimate"]


def test_iz_not_judged_across_an_inverter():
    # the AC breaker feeds the inverter; the strings behind it are DC cables it does not protect
    doc = load({"profiles": ["iec60364"], "installation": {"system": "1P+N"},
                "sources": [{"type": "grid", "children": [
                    {"type": "breaker", "in_A": 50, "children": [
                        {"type": "inverter", "cable": {"section_mm2": 10}, "children": [
                            {"type": "pv_array", "id": "S1", "cable": {"section_mm2": 4}},
                            {"type": "pv_array", "id": "S2", "cable": {"section_mm2": 4}}]}]}]}]})
    fs = [f for f in check(doc) if f.rule == "iec60364.iz-estimate"]
    assert [f.level for f in fs] == ["info"] and "S1" not in fs[0].message


def test_three_phase_load_on_a_single_phase_circuit():
    def doc(*kids):
        return load({"installation": {"earthing": "TT", "system": "3P+N", "un_V": 400},
                     "sources": [{"type": "grid", "children": [{"type": "board", "children": list(kids)}]}]})

    def flagged(*kids):
        return [f.node for f in check(doc(*kids)) if f.rule == "core.phases-feeder"]

    motor = {"type": "motor", "id": "M", "phases": 3}
    assert flagged({"type": "breaker", "poles": "1P+N", "in_A": 16, "children": [motor]}) == ["M"]
    assert flagged({"type": "breaker", "in_A": 16, "children": [{**motor, "cable": {"cores": "3G", "section_mm2": 2.5}}]}) == ["M"]
    assert not flagged({"type": "breaker", "poles": "3P", "in_A": 16, "children": [motor]})
    assert not flagged({"type": "breaker", "in_A": 16, "children": [motor]})  # nothing says otherwise
    assert not flagged({"type": "breaker", "poles": "1P+N", "in_A": 16, "children": [  # a drive makes three phases
        {"type": "motor_starter", "method": "vfd", "children": [motor]}]})


def test_iec60364_sockets_need_30ma():
    def d(children, premises="commercial", profiles=("iec60364",)):
        return load({"profiles": list(profiles), "installation": {"premises": premises},
                     "sources": [{"type": "grid", "children": children}]})

    def mcb(load, in_a=16):
        return {"type": "breaker", "in_A": in_a, "children": [load]}

    rcd = {"type": "rcd", "idn_mA": 30, "in_A": 40, "children": [mcb({"type": "socket"})]}
    assert [f.node for f in check(d([mcb({"type": "socket", "id": "S"})])) if f.rule == "iec60364.rcd-30mA"] == ["S"]
    assert not [f for f in check(d([rcd])) if f.rule == "iec60364.rcd-30mA"]
    assert not [f for f in check(d([mcb({"type": "socket"}, 63)])) if f.rule == "iec60364.rcd-30mA"]
    # luminaires: dwellings only
    assert [f for f in check(d([mcb({"type": "lighting"})], "dwelling")) if f.rule == "iec60364.rcd-30mA"]
    assert not [f for f in check(d([mcb({"type": "lighting"})])) if f.rule == "iec60364.rcd-30mA"]
    # with a national profile, left to it (no duplicate)
    both = d([mcb({"type": "socket"})], profiles=("vde0100", "iec60364"))
    assert [f.rule for f in check(both) if f.rule.endswith("rcd-30mA")] == ["vde0100.rcd-30mA"]


def test_view_direction_left_right_is_reported():
    def found(direction):
        d = load({"views": [{"id": "v1", "kind": "single-line", "direction": direction}],
                  "sources": [{"type": "grid", "children": [{"type": "breaker", "in_A": 16, "children": [
                      {"type": "socket"}]}]}]})
        return [f.message for f in check(d) if f.rule == "core.view-direction"]
    assert found("down") == [] and found("up") == []
    assert len(found("right")) == 1 and "v1" in found("right")[0] and "'right'" in found("right")[0]
    assert len(found("left")) == 1


def test_neutral_pole_on_a_network_without_neutral():
    def found(system, poles, between=None):
        board = {"type": "board", "children": [{"type": "breaker", "id": "Q", "in_A": 10, "poles": poles,
                                                "children": [{"type": "socket"}]}]}
        if between:
            board = {"type": between, "children": [board]}
        d = load({"installation": {"system": system, "un_V": 400},
                  "sources": [{"type": "grid", "children": [board]}]})
        return [f.node for f in check(d) if f.rule == "core.neutral-missing"]
    assert found("3P", "1P+N") == ["Q"] and found("3P", "3P+N") == ["Q"]
    assert found("3P", "2P") == [] and found("3P+N", "1P+N") == [] and found("3P", "4P") == []
    assert found("2P", "1P+N") == ["Q"] and found("2P", "2P") == [] and found("split-phase", "1P+N") == []
    assert found("3P", "1P+N", "transformer") == []  # the transformer may make its own neutral
    assert found("3P", "1P+N", "power_supply") == []  # system not known after a converter


def test_load_current_above_its_protection():
    def found(item, in_a=16, poles="1P+N", count=None, system="1P+N"):
        dev = {"type": "breaker", "id": "Q", "in_A": in_a, "poles": poles, "children": [dict(item, id="L")]}
        if count:
            dev["count"] = count
        d = load({"installation": {"system": system, "un_V": 400 if system.startswith("3") else 230},
                  "sources": [{"type": "grid", "children": [dev]}]})
        return [f.message for f in check(d) if f.rule == "core.load-current"]
    assert found({"type": "heating", "p_kW": 2}) == []  # 8.7 A
    assert found({"type": "ev_charger", "p_kW": 3.7}) == []  # 16.1 A on 16 A: the rounding of the power
    assert len(found({"type": "heating", "p_kW": 5})) == 1  # 21.7 A
    msg = found({"type": "lighting", "p_kW": 0.8, "count": 4}, in_a=10)  # 4 x 0.8 kW: 13.9 A
    assert len(msg) == 1 and "4 x 0.8 kW" in msg[0] and "count" in msg[0]
    assert found({"type": "lighting", "p_kW": 0.8}, in_a=10, count=4) == []  # 4 circuits of one lamp each
    msg = found({"type": "load", "p_kW": 12}, in_a=10, count=6)  # each of the 6 circuits feeds 12 kW
    assert len(msg) == 1 and "6" in msg[0] and "count" in msg[0]
    assert found({"type": "motor", "p_kW": 30, "phases": 3}, in_a=63, poles="3P", system="3P+N") == []  # 43 A
    assert len(found({"type": "load", "p_kW": 72, "cos_phi": 0.9}, in_a=100, poles="4P", system="3P+N")) == 1
    assert found({"type": "load", "p_kW": 15, "cos_phi": 0.7}, in_a=80, poles="2P", system="3P+N") == []  # 400 V?


def test_load_current_at_the_voltage_of_its_network():
    def found(installation, top, item, kids_of=None):
        node = dict(item, id="L")
        d = load({"installation": installation, "sources": [dict(top, children=[node]) if kids_of is None else
                                                             dict(top, children=[kids_of(node)])]})
        return [f.message for f in check(d) if f.rule == "core.load-current"]
    us = {"system": "3P+N", "un_V": 208, "uln_V": 120}
    grid = {"type": "grid"}

    def stepped_up(poles, in_a):  # 208 V installation, 480 V after a transformer
        return lambda load_: {"type": "transformer", "u1_V": 208, "u2_V": 480, "children": [
            {"type": "breaker", "in_A": in_a, "poles": poles, "children": [load_]}]}
    assert found(us, grid, {"type": "motor", "p_kW": 20, "phases": 3}, stepped_up("3P", 40)) == []  # 24 A
    assert found(us, grid, {"type": "lighting", "p_kW": 4, "un_V": 277}, stepped_up("1P", 20)) == []  # 14.4 A
    split = {"system": "split-phase", "un_V": 240, "uln_V": 120}

    def breaker(poles, in_a, cable=None):
        return lambda load_: {"type": "breaker", "in_A": in_a, **({"poles": poles} if poles else {}),
                              **({"cable": {"cores": cable}} if cable else {}), "children": [load_]}
    assert len(found(split, grid, {"type": "cooking", "p_kW": 9.6}, breaker("2P", 30, "3-#10+G"))) == 1  # 40 A
    assert len(found(split, grid, {"type": "cooking", "p_kW": 9.6}, breaker(None, 30))) == 1  # 240 V: 40 A
    assert len(found({"system": "split-phase", "un_V": 240}, grid, {"type": "heating", "p_kW": 2.4},
                     breaker("1P", 15))) == 1  # 120 V: 20 A
    assert found({"system": "split-phase", "un_V": 200}, grid, {"type": "heating", "p_kW": 2.4},
                 breaker("2P", 15)) == []  # 200 V: 12 A
    dc = {"system": "1P+N", "un_V": 230, "uln_V": 230}
    battery = {"type": "battery", "un_V": 48, "capacity_kWh": 5}
    assert found(dc, battery, {"type": "load", "p_kW": 0.5, "un_V": 48}, breaker("1P", 16)) == []  # 10.4 A
    assert len(found(dc, battery, {"type": "load", "p_kW": 1.2, "un_V": 48}, breaker("1P", 16))) == 1  # 25 A
    assert found(dc, battery, {"type": "load", "p_kW": 1.2}, breaker("1P", 16)) == []  # voltage not known


def test_load_current_poles_of_a_socket_and_below_a_transformer():
    def found(top_kids, installation=None):
        d = load({"installation": installation or {"system": "3P+N", "un_V": 400},
                  "sources": [{"type": "grid", "children": top_kids}]})
        return [f.node for f in check(d) if f.rule == "core.load-current"]
    socket = {"type": "socket", "id": "L", "p_kW": 20, "poles": "3P+N+T", "cos_phi": 0.9}  # 32 A three-phase
    assert found([{"type": "rcbo", "in_A": 32, "poles": "4P", "children": [socket]}]) == []
    heater = {"type": "heating", "id": "L", "p_kW": 5}  # 21.7 A at 230 V
    below = {"type": "transformer", "u1_V": 20000, "u2_V": 400, "children": [
        {"type": "breaker", "in_A": 16, "poles": "1P+N", "children": [heater]}]}
    assert found([below]) == ["L"]  # phase to neutral below a 400 V secondary


def test_views_starting_at_the_same_sheet_number():
    doc = {"installation": {"earthing": "TT", "system": "1P+N", "un_V": 230},
           "sources": [{"type": "grid", "children": [{"type": "breaker", "in_A": 16, "children": [{"type": "socket"}]}]}],
           "views": [{"id": "ml", "kind": "multi-line", "first_folio": 10}, {"id": "sld", "first_folio": 10},
                     {"id": "more", "first_folio": 12}]}
    found = [f for f in check(load(doc)) if f.rule == "core.folio-duplicate"]
    assert len(found) == 1 and "'sld'" in found[0].message and "'ml'" in found[0].message
    doc["views"] = [{"id": "ml", "kind": "multi-line"}, {"id": "sld", "first_folio": 1}]  # the first starts at 1
    assert [f.rule for f in check(load(doc)) if f.rule == "core.folio-duplicate"] == ["core.folio-duplicate"]
    doc["views"] = [{"id": "ml", "kind": "multi-line"}, {"id": "sld"}]  # the second follows the first
    assert not [f for f in check(load(doc)) if f.rule == "core.folio-duplicate"]


def test_views_whose_sheets_overlap_the_ones_before(tmp_path):
    from uniwire.render import drawing_set_findings, render_pdf, render_views
    from uniwire.render.about import About, about_page
    board = {"type": "breaker", "in_A": 40, "children": [{"type": "board", "id": "B", "own_sheet": True, "children": [
        {"type": "breaker", "in_A": 16, "children": [{"type": "socket"}]}]}]}
    doc = {"installation": {"earthing": "TT", "system": "1P+N", "un_V": 230},
           "sources": [{"type": "grid", "children": [board]}]}

    def found(views):
        d = load({**doc, "views": views})
        counts: list = []
        render_views(d, counts=counts)
        return [(f.rule, f.message) for f in drawing_set_findings(counts)]

    assert len(render_views(load(doc))) == 2  # the board on its own sheet: a view has two sheets
    (rule, msg), = found([{"id": "a", "first_folio": 10}, {"id": "b", "first_folio": 11}])  # 11: the 2nd of 'a'
    assert rule == "core.folio-overlap" and "'b'" in msg and "'a'" in msg and "12" in msg
    assert found([{"id": "a", "first_folio": 10}, {"id": "b", "first_folio": 12}]) == []  # follows on
    assert found([{"id": "a", "first_folio": 10}, {"id": "b", "first_folio": 1}]) == []  # an earlier range, free
    # runs into the one before: 'b' asks for 9 and 10 while 'a' has 10 and 11
    assert [r for r, _ in found([{"id": "a", "first_folio": 10}, {"id": "b", "first_folio": 9}])] == [
        "core.folio-overlap"]
    # same first sheet: core.folio-duplicate (a check rule) only
    clash = [{"id": "a", "first_folio": 10}, {"id": "b", "first_folio": 10}]
    assert found(clash) == []
    assert [f.rule for f in check(load({**doc, "views": clash})) if f.rule.startswith("core.folio")] == [
        "core.folio-duplicate"]
    # check does not draw anything for it; the PDF of every view reports it, in the language of the document
    views = [{"id": "a", "first_folio": 10}, {"id": "b", "first_folio": 11}]
    overlap = load({**doc, "meta": {"lang": "fr"}, "views": views})
    assert not [f for f in check(overlap) if f.rule == "core.folio-overlap"]
    out: list = []
    render_pdf(overlap, tmp_path / "set.pdf", all_views=True, findings=out)
    assert [f.rule for f in out] == ["core.folio-overlap"]
    counts: list = []
    render_views(overlap, counts=counts)
    fr = drawing_set_findings(counts, overlap.meta.lang)
    page = about_page(overlap, 297, 210, ["a", "b"], About(), fr)
    texts = " ".join(t.text for t in _texts(page.root))
    assert "folio 12" in texts


def _texts(item):
    from uniwire.render.scene import Group, Text
    if isinstance(item, Text):
        yield item
    elif isinstance(item, Group):
        for c in item.items:
            yield from _texts(c)
