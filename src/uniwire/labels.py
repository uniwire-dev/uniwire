"""Displayed text: annotations next to symbols and cells of the outgoing-feeder table."""

from __future__ import annotations

import contextvars
import re
from collections.abc import Iterable
from typing import Any, Optional

from . import registry
from .i18n import DECIMAL_COMMA, cyrillic, normalize_lang, render_lang
from .i18n import t as _t
from .model import Cable, NodeBase
from .units import fmt, fmt_power, fmt_sensitivity

PROTECTIVE = {"breaker", "rcbo", "main_breaker", "fuse", "fuse_switch", "rcd", "switch_disconnector",
              "disconnector", "motor_starter"}


def _g(node: Any, name: str) -> Any:
    return getattr(node, name, None)


#: Whether the document being drawn follows North-American practice (NEC / CEC): set by the renderer.
NORTH_AMERICAN: contextvars.ContextVar[bool] = contextvars.ContextVar("uniwire_north_american", default=False)
# kind of each declared interlock key ("trapped_key", "electrical"...), for the drawing being made
INTERLOCK_KINDS: contextvars.ContextVar[Optional[dict[str, str]]] = contextvars.ContextVar("uniwire_interlock_kinds",
                                                                                          default=None)
# name of each node of the drawing being made (its tag, else its label), by id: what an off-page reference that
# targets a node by its id prints in place of that id
NODE_NAMES: contextvars.ContextVar[Optional[dict[str, str]]] = contextvars.ContextVar("uniwire_node_names",
                                                                                      default=None)


def node_names(doc: Any) -> dict[str, str]:
    """Tag (else label) of each node of ``doc`` that has one, by id."""
    from .resolve import iter_nodes
    return {n.id: n.ref or n.label for n, _, _ in iter_nodes(doc) if n.id and (n.ref or n.label)}


def target_text(target: Optional[str]) -> str:
    """What an off-page reference says it leads to: its ``target``, or when that is the id of a node of the
    document, the tag (else the label) of that node, never its bare id."""
    t = str(target or "")
    return (NODE_NAMES.get() or {}).get(t, t)


def north_american(doc: Any) -> bool:
    """A document following the NEC / CEC (installation standard or rule profile)."""
    std = (doc.installation.standard or "").upper()
    return any(k in std for k in ("NEC", "NFPA", "CEC", "CSA")) or any(p.lower().startswith("nec") for p in doc.profiles)


def rcd_kind(node: Any) -> str:
    """The kind of residual-current protection as written: 'type A' (IEC), or under North-American practice
    'GFCI' (personnel protection, 6 mA or less) and 'GFPE' (equipment), where the IEC types do not apply."""
    if NORTH_AMERICAN.get():
        idn = _g(node, "idn_mA")
        return "" if idn is None else "GFCI" if idn <= 6 else "GFPE"
    return _t("label.rcd_type", render_lang(), type=node.rcd_type) if _g(node, "rcd_type") else ""


def _rcd_text(node: Any) -> str:
    parts = []
    if _g(node, "idn_mA") is not None:
        parts.append(fmt_sensitivity(node.idn_mA))
    if rcd_kind(node):
        parts.append(rcd_kind(node))
    delay = str(_g(node, "delay") or "").strip()
    if delay.upper() == "S" or _g(node, "selective"):
        parts.append("S")
    elif delay and delay.lower() not in ("inst", "instantaneous"):
        # free-text delay: '0.5 s', 'retardable', or a bare number of milliseconds
        parts.append(f"{delay} ms" if delay.replace(".", "", 1).isdigit() else delay)
    return " ".join(parts)


def part_number(node: Any) -> Optional[str]:
    """Part number: ``product.part_number`` takes precedence over ``part_number``."""
    prod = _g(node, "product")
    return (prod.part_number if prod is not None and prod.part_number else None) or _g(node, "part_number")


def _manufacturer(node: Any) -> Optional[str]:
    """Manufacturer: ``product.manufacturer`` takes precedence over ``manufacturer``."""
    prod = _g(node, "product")
    return (prod.manufacturer if prod is not None and prod.manufacturer else None) or _g(node, "manufacturer")


def _amps(text: Any) -> str:
    """A setting range with its unit, '9-13 A'; a range given as words ('to confirm') stays as written."""
    s = str(text or "")
    if re.fullmatch(r"\s*0+(?:[.,]0*)?\s*", s):  # a range of 0 is no range: nothing printed rather than '0 A'
        return ""
    return f"{s} A" if re.search(r"\d", s) and not re.search(r"\d\s*A\b", s) else s


def protection_short(node: Any) -> str:
    """'C16', '40 A 30 mA', 'gG 32 A', '63 A / 32 A'...: the number and its unit apart, as everywhere on the drawing."""
    t = node.type
    in_a = _g(node, "in_A")
    if t == "breaker":
        return f"{node.curve}{fmt(in_a) if in_a else ''}" if node.curve else (fmt(in_a, " A") if in_a else "")
    if t == "rcbo":  # 'C16 30 mA', or '20 A 5 mA' without a curve
        rating = f"{node.curve}{fmt(in_a) if in_a else ''}" if node.curve else (fmt(in_a, " A") if in_a else "")
        return f"{rating} {fmt_sensitivity(node.idn_mA)}".strip()
    if t == "main_breaker":
        r = _amps(node.range_A) if node.range_A else fmt(in_a, " A") if in_a else ""
        return f"{r} {fmt_sensitivity(node.idn_mA)}".strip()
    amps = fmt(in_a, " A") if in_a else ""  # a rating of 0 is no rating: nothing printed rather than '0 A'
    if t == "rcd":
        return f"{amps} {fmt_sensitivity(node.idn_mA)}".strip()
    if t == "fuse":
        return f"{node.fuse_class or ''} {amps}".strip()
    if t == "fuse_switch":
        return f"{amps} / {fmt(node.fuse_A, ' A') if node.fuse_A else ''}".strip(" /")
    if t in ("switch_disconnector", "disconnector", "motor_starter", "spare"):
        return amps
    return ""


def _ratio(u1: float, u2: float) -> str:
    """Voltage ratio of a transformer, in one unit when both sides allow it: '22/11 kV', '400/230 V', '20 kV/400 V'."""
    if u1 >= 1000 and u2 >= 1000:
        return f"{fmt(u1 / 1000)}/{fmt(u2 / 1000)} kV"
    if u1 < 1000 and u2 < 1000:
        return f"{fmt(u1)}/{fmt(u2)} V"
    return f"{fmt(u1 / 1000)} kV/{fmt(u2)} V" if u1 >= 1000 else f"{fmt(u1)} V/{fmt(u2 / 1000)} kV"


def ref_label(ref: Optional[str], label: Optional[str]) -> str:
    """Name of a node from its tag and label, the tag once when the label already starts with it."""
    if ref and label and (label == ref or label.startswith(ref + " ")):
        return label
    return " ".join(x for x in (ref, label) if x)


def without_ref(label: str, ref: Optional[str]) -> str:
    """``label`` without a leading copy of the tag printed above it ('TX-A 3150 kVA' under 'TX-A')."""
    if ref and label.startswith(ref) and (len(label) == len(ref) or label[len(ref)] in " -:,/"):
        # separators after the tag, a dash only as a separator ("-Q1 - feeders"), not the start of a second tag
        return re.sub(r"^[\s:,/]*(?:-\s+)?", "", label[len(ref):]).rstrip()
    return label


def awg_text(size: str) -> str:
    """'12' -> '#12', '4/0' and '250 kcmil' unchanged."""
    size = size.strip()
    return f"#{size}" if size.isdigit() else size


POLES_CONDUCTORS = {"1P": 2, "1P+N": 2, "2P": 2, "3P": 3, "3P+N": 4, "4P": 4}
SYSTEM_CONDUCTORS = {"1P+N": 2, "2P": 2, "DC": 2, "3P": 3, "3P+N": 4, "split-phase": 3}
THREE_PHASE_POLES = ("3P", "3P+N", "4P")


def conductor_count(chain: list[Any], system: Optional[str] = None) -> Optional[int]:
    """Live conductors (phases + neutral, without PE) of a feeder.

    ``chain``: the final node then its ancestors up to the feeding busbar. In order of precedence: cable
    cores ('3G' -> 2, '5G' -> 4, '4-#10+G' -> 4), poles of the nearest protection, phase of a single-phase circuit, number of
    phases of a motor, then the supply ``system``.
    """
    for n in chain:
        c = _g(n, "cable")
        cores = (c.cores or "") if c is not None else ""
        if len(cores) == 2 and cores[0].isdigit() and cores[1] in "Gg":  # 'G' composition includes the PE
            return int(cores[0]) - 1
        m = re.match(r"(?:\d+x\()?(\d)-[^+]*\+G", cores)  # North-American '4-#10+G', '3x(4-600 kcmil)+G'
        if m:
            return int(m[1])
    for n in chain:
        poles = _g(n, "poles")
        if poles in POLES_CONDUCTORS and n.type in PROTECTIVE | {"spare"}:
            return POLES_CONDUCTORS[poles]
    for n in chain:
        ph = _g(n, "phase")
        if ph:
            return 3 if ph == "L1L2L3" else 2
    if chain and _g(chain[0], "phases"):
        return 2 if chain[0].phases == 1 else 3
    return SYSTEM_CONDUCTORS.get(system or "")


Mark = tuple[int, bool]  # conductor-count mark: (counted conductors, separate neutral)
SWITCHING = PROTECTIVE | {"contactor", "transfer_switch", "impulse_relay"}
#: Whether the line of a supply system carries a neutral.
SYSTEM_NEUTRAL = {"1P+N": True, "2P": False, "DC": False, "3P": False, "3P+N": True, "split-phase": True}
TWO_PHASES = ("L1L2", "L2L3", "L1L3")


def _one_phase(n: int, neutral: Optional[bool], phase: Optional[str] = None) -> Mark:
    """Mark of a line of ``n`` live conductors: one phase and a neutral is always one stroke and '+N' ('L1+N'),
    whatever the device cuts; without a neutral on the line (``neutral`` False), or on two phases, the conductors
    are counted. ``neutral`` None: not known (no system declared), a neutral is assumed."""
    if n == 2 and neutral is not False and phase not in TWO_PHASES:
        return (1, True)
    return (n, False)


def system_mark(system: Optional[str]) -> Optional[Mark]:
    """Mark of a supply line: every live conductor counted ('3P+N' -> 4), one phase and the neutral '+N'."""
    n = SYSTEM_CONDUCTORS.get(system or "")
    return _one_phase(n, SYSTEM_NEUTRAL.get(system or "")) if n else None


def poles_mark(poles: Optional[str], neutral_downstream: bool = False, neutral: Optional[bool] = None,
               phase: Optional[str] = None) -> Optional[Mark]:
    """Mark of the line leaving a switching device of ``poles``.

    '4P' (neutral switched): 4 conductors; '3P+N': the phases plus a neutral that is not cut; '3P': three
    conductors, or three plus an uncut neutral when circuits below need one; '1P', '1P+N', '2P': one phase and
    the neutral ('+N'). A device passes on the neutral of its supply and never makes one: on a line without a
    neutral (``neutral`` False) no '+N', the poles are counted; nor on two phases (``phase`` 'L1L2').
    """
    if poles not in POLES_CONDUCTORS:
        return None
    if neutral is False:
        return (min(int(poles[0]), 3) if poles[0] != "1" else 2, False)
    if poles in ("1P", "1P+N", "2P"):
        return _one_phase(2, True, phase)
    if poles == "3P":
        return (3, neutral_downstream)
    return (3, True) if poles == "3P+N" else (4, False)


def feeder_mark(chain: list[Any], system: Optional[str] = None, neutral: Optional[bool] = None,
                above: Optional[Mark] = None) -> Optional[Mark]:
    """Mark of an outgoing cable: :func:`conductor_count`, else the conductors of the line it leaves (``above``:
    the mark of that line, below a two-pole device its two conductors, not the installation's), else those of
    ``system``. The neutral is shown apart ('3+N', '+N') when the nearest switching device leaves it uncut, and
    only on a line that has one (``neutral``: whether it has, None when not known). A DC feeder has no neutral:
    its two poles are counted."""
    if system == "DC":
        n = conductor_count(chain, system)
        return (n, False) if n else None
    n = conductor_count(chain, None)
    if not n:
        if above is not None:
            return above
        n = SYSTEM_CONDUCTORS.get(system or "")
    if neutral is None and system:
        neutral = SYSTEM_NEUTRAL.get(system)
    if not n:
        return None
    phase = next((_g(c, "phase") for c in chain if _g(c, "phase")), None)
    poles = next((_g(c, "poles") for c in chain if c.type in SWITCHING | {"spare"} and _g(c, "poles")), None)
    if n == 2:
        if system == "split-phase" and poles == "2P":
            phase = "L1L2"  # split-phase: a two-pole device is on both lines (240 V)
        return _one_phase(2, neutral, phase)
    if n == 4:
        if neutral is False:
            return (3, False)  # a spare core: no neutral on the line to carry
        return (3, True) if poles in ("3P", "3P+N") else (4, False)
    return (n, False)


def cable_in_awg(c: Optional[Cable]) -> bool:
    """Whether a cable is written with its North-American size: an AWG / kcmil size, unless the composition is
    written the IEC way with a section in mm² ('3G' + 2.5; a count of conductors '2x' takes the AWG size). A
    document following the NEC is always written with its AWG sizes."""
    if c is None or not c.size_awg:
        return False
    if NORTH_AMERICAN.get():
        return True
    cores = (c.cores or "").rstrip()
    return c.section_mm2 is None or not cores.endswith("G")


def cable_text(c: Optional[Cable]) -> str:
    """'3G2,5', '4x(2x1x240)', '2x(5G16)', '4x25+PE16'; North-American sizes when given, unless the composition is written the
    IEC way ('3G' + mm²): '2-#12', '3x(4-600 kcmil)' (the section in mm² then only serves the checks)."""
    if c is None:
        return ""
    s = ""
    cores = c.cores or ""
    if c.section_mm2 is not None and not cable_in_awg(c):
        sec = fmt(c.section_mm2)
        if cores.isdigit():  # a bare count of conductors: '2' and 1.5 mm² -> '2x1.5', not '21.5'
            cores += "x"
        glue = "" if cores[-1:] in ("G", "x", "×", "-") else " "  # '5G2.5', '2x1.5'; 'busbar 2000'
        if cores and (cores.endswith(")") or re.search(r"\d$", cores)):
            s = cores  # the composition already has its sections ('3x150+70', '4x(1x240)')
        else:
            s = f"{cores}{glue}{sec}" if cores else sec
        if c.pe_section_mm2 and "G" not in cores.upper() and "+" not in s:
            s += f"+PE{fmt(c.pe_section_mm2)}"  # protective conductor run beside the cores: '4x25+PE16'
    elif c.size_awg:
        size = awg_text(c.size_awg)
        if not cores:
            s = size
        elif re.search(re.escape(size) + r"(?![\d/])", cores):  # composition already spells the size: '2-#12+G'
            return cores  # (the size itself, not a digit of it: '6G' with #6 is not '5-#6+G')
        elif re.fullmatch(r"\d+G", cores.strip()) and int(cores.strip()[:-1]) > 1:  # '3G' + #12: '2-#12+G'
            s = f"{int(cores.strip()[:-1]) - 1}-{size}+G"
        else:
            s = f"{cores}{size}" if cores[-1] in "-x×" else f"{cores} {size}"
    elif cores:
        return cores
    if s and c.parallel and c.parallel > 1 and not states_runs(s):
        s = f"{c.parallel}x({s})"
    return s


def states_runs(composition: str) -> bool:
    """Whether a cable composition already counts its runs in parallel: '4x(4x1x240)', '2 x (5G16)',
    '3x(4-600 kcmil)', as :func:`cable_text` would write them (the count is not repeated around it)."""
    return bool(re.match(r"\s*\d+\s*[x×]\s*\(", composition or ""))


def words(text: str) -> list[str]:
    """The words of ``text`` as written between spaces, case aside, without the punctuation around them
    ('(night' -> 'night'; 'C1-C2' and '1P+N' stay whole)."""
    return [w for w in (re.sub(r"^[\W_]+|[\W_]+$", "", w) for w in text.casefold().split()) if w]


def says(label: str, line: str) -> bool:
    """Whether ``label`` already says ``line``: it holds its words, one after the other ('Type 2' in 'SPD type 2';
    not '16 A' in '116 A', 'C' in a word starting with C, nor 'C2' in 'C1-C2')."""
    want, have = words(line), words(label)
    return bool(want) and any(have[i:i + len(want)] == want for i in range(len(have) - len(want) + 1))


def cable_caption(c: Optional[Cable], length: bool = True) -> str:
    """'W7 U1000R2V 5G6 38 m': tag, designation, composition (:func:`drawn_cable_text`) and length of a cable,
    each said once: a composition the designation already gives is not written again, nor a designation that is
    only the composition ('' without a composition nor a designation: a bare length says nothing)."""
    if c is None:
        return ""
    comp = drawn_cable_text(c)
    name = c.designation or ""
    if not (comp or name):
        return ""
    if comp and name and says(name, comp):
        comp = ""  # 'U1000R2V 3G2.5' already gives its composition
    elif comp and name and says(comp, name):
        name = ""  # a designation that only repeats the composition
    if c.ref and name and says(name, c.ref):
        name = ""
    return " ".join(x for x in (c.ref, name, comp, fmt(c.length_m, " m") if length and c.length_m else "") if x)


def drawn_cable_text(c: Optional[Cable]) -> str:
    """:func:`cable_text` written on the drawing: a section without composition gets its unit ('10 mm²'), since
    no column heading gives it there."""
    s = cable_text(c)
    return f"{s} mm²" if re.fullmatch(r"\d+(?:[.,]\d+)?", s) else s


def _protocols(names: list[str], width: int = 24) -> str:
    """The protocols of a PLC on one short line: whole names only, an ellipsis for the ones left out."""
    text = ""
    for name in names:
        joined = f"{text}, {name}" if text else name
        if len(joined) > width and text:
            return text + " …"
        text = joined
    return text


def protection_class_text(node: Any, lang: str = "en") -> str:
    """'Class II' / 'Class III' for equipment with no protective-earth terminal; '' otherwise."""
    cls = _g(node, "protection_class")
    if cls == "II":
        return _t("ann.class_ii", lang)
    if cls == "III":
        return _t("ann.class_iii", lang)
    return ""


def _with_class(lines: list[str], node: Any, lang: str) -> list[str]:
    cls = protection_class_text(node, lang)
    if cls:
        lines.insert(0, cls)
    return lines


def annotation(node: NodeBase, lang: str = "en", show_label: bool = False) -> list[str]:
    """Text lines to the right of the symbol (without the tag, which the renderer adds in bold).

    ``lang`` selects the language of the few translated words (see :mod:`uniwire.i18n`).
    """
    lang = normalize_lang(lang)
    t = node.type  # type: ignore[attr-defined]
    g = lambda n: _g(node, n)  # noqa: E731
    lines: list[str] = []
    if t == "grid":
        lines += [node.label or g("supply") or ""]
        if g("supply") and node.label:
            lines.append(g("supply"))
        if g("un_V"):
            lines.append(fmt(g("un_V"), " V"))
        return _with_class([x for x in lines if x], node, lang)
    if node.label and (show_label or t not in ("breaker", "rcbo", "rcd", "fuse", "fuse_switch")) \
            and registry.category(t) != "load":
        lines.append(node.label)
    if t == "transformer":
        lines += [fmt(g("sn_kVA"), " kVA") if g("sn_kVA") else "",
                  _ratio(g("u1_V"), g("u2_V")) if g("u1_V") and g("u2_V") else "",
                  " ".join(x for x in (g("coupling"), f"ucc {fmt(g('ucc_pct'))}%" if g("ucc_pct") else "") if x)]
    elif t == "generator":
        lines += [fmt(g("sn_kVA"), " kVA") if g("sn_kVA") else fmt(g("p_kW"), " kW") if g("p_kW") else "",
                  fmt(g("un_V"), " V") if g("un_V") else ""]
    elif t == "ups":
        lines += [fmt(g("sn_kVA"), " kVA") if g("sn_kVA") else "",
                  f"{fmt(g('autonomy_min'))} min" if g("autonomy_min") else ""]
    elif t == "inverter":
        n = f"{g('count')} x " if g("count") and g("count") > 1 else ""
        lines += [f"{n}{fmt(g('p_kVA'), ' kVA')}" if g("p_kVA") else ""]
    elif t == "meter":
        lines += [g("kind") or "", fmt(g("in_A"), " A") if g("in_A") else ""]
    elif t in ("breaker", "rcbo"):
        if g("frame_A") and not g("in_A"):
            lines.append(_t("ann.frame", lang, frame=fmt(g("frame_A"))))
        lines.append(protection_short(node))
        extra = []
        if g("icn_kA"):
            extra.append(fmt(g("icn_kA"), " kA"))
        if g("poles"):
            extra.append(g("poles"))
        if extra:
            lines.append(" ".join(extra))
        if t == "rcbo":
            kind = _rcd_text(node).replace(fmt_sensitivity(g("idn_mA")), "").strip()
            shown = " ".join([*lines, node.ref or "", g("range") or ""]).split()
            if not (kind == rcd_kind(node) and kind in shown):
                lines.append(kind)  # not when the text shown (label, tag, range) already says it
            if g("idn_range_mA"):
                lines.append(f"IΔn {g('idn_range_mA')} mA")
        if g("ir_A"):
            lines.append(f"Ir {fmt(g('ir_A'))} A")
        if g("range") and len(lines) < 4:
            lines.insert(0, g("range"))
    elif t == "main_breaker":
        r = g("range_A")
        lines += [_amps(r) if r else fmt(g("in_A"), " A") if g("in_A") else "", _rcd_text(node), g("poles") or "",
                  fmt(g("subscribed_kVA"), " kVA") if g("subscribed_kVA") else ""]
    elif t == "rcd":
        lines += [fmt(g("in_A"), " A") if g("in_A") else "", _rcd_text(node),
                  f"IΔn {g('idn_range_mA')} mA" if g("idn_range_mA") else ""]
    elif t in ("fuse", "fuse_switch", "switch_disconnector", "disconnector"):
        lines += [protection_short(node), g("poles") or ""]
    elif t == "contactor":
        lines += [fmt(g("in_A"), " A") if g("in_A") else "", _t("ann.off_peak", lang) if g("function") == "HC" else ""]
    elif t == "impulse_relay":
        lines += [fmt(g("in_A"), " A") if g("in_A") else ""]
    elif t == "thermal_relay":
        rng = str(g("range_A") or "")
        if normalize_lang(lang) in DECIMAL_COMMA:  # the decimal comma of the rest of the text
            rng = re.sub(r"(?<=\d)\.(?=\d)", ",", rng)
        lines += [_amps(rng), f"Ir {fmt(g('setting_A'))} A" if g("setting_A") else ""]
    elif t == "motor_starter":
        lines += [fmt(g("p_kW"), " kW") if g("p_kW") else "", fmt(g("in_A"), " A") if g("in_A") else ""]
    elif t == "transfer_switch":
        lines += [fmt(g("in_A"), " A") if g("in_A") else "", {"automatic": _t("ann.automatic", lang), "manual": _t("ann.manual", lang)}.get(g("mode") or "", "")]
    elif t == "spd":
        lines += [_t("ann.spd_type", lang, type=g("spd_type")) if g("spd_type") else "",
                  fmt(g("imax_kA"), " kA") if g("imax_kA") else ""]
    elif t == "busbar":
        lines += [fmt(g("in_A"), " A") if g("in_A") else "", g("dimensions") or ""]
    elif t == "board":
        lines += [fmt(g("ik_kA"), " kA") if g("ik_kA") else ""]
    elif t == "earth":
        lines += [fmt(g("resistance_ohm"), " Ω") if g("resistance_ohm") else ""]
    elif t == "pv_array":
        mod = f"{g('modules')} x {fmt(g('module_W'))} {_t('ann.peak_power_unit', lang)}" if g("modules") and g("module_W") else ""
        lines += [mod, fmt(g("p_kW"), " " + _t("ann.peak_power_kunit", lang)) if g("p_kW") else ""]
    elif t == "dc_converter":
        lines += [fmt(g("un_V"), " V") if g("un_V") else "", fmt(g("in_A"), " A") if g("in_A") else ""]
    elif t == "battery":
        lines += [fmt(g("capacity_kWh"), " kWh") if g("capacity_kWh") else "", fmt(g("un_V"), " V") if g("un_V") else ""]
    elif t == "motor":
        lines += [fmt(g("p_kW"), " kW") if g("p_kW") else ""]
    elif t == "offpage":
        lines += [target_text(g("target"))]
    elif t == "plc":
        mods = g("modules") or []
        lines += [part_number(node) or "", _t("ann.modules", lang, count=len(mods)) if mods else "",
                  _protocols(g("protocols") or [])]
    elif t == "power_supply":
        u = f"{fmt(g('u1_V'))}/{fmt(g('u2_V'))} V {g('output') or ''}".strip() if g("u1_V") and g("u2_V") else ""
        lines += [u, fmt(g("in_A"), " A") if g("in_A") else ""]
    n = g("count")
    if n and n > 1 and t != "inverter":  # identical items drawn once ("x 24"); an inverter writes "8 x 0.3 kVA"
        lines.insert(0, f"x {n}")
    lines.append(state_text(node, lang))
    return _with_class([x for x in lines if x], node, lang)


def state_text(node: Any, lang: str = "en", normally_open: bool = False, locks: Iterable[str] = ()) -> str:
    """'N.O., key K1': normally-open state and interlock keys of a switching device (or of a link)."""
    parts = []
    if normally_open or _g(node, "normal_state") == "open":
        parts.append(_t("ann.normally_open", lang))
    keys = list(dict.fromkeys([*(_g(node, "locks") or []), *locks]))
    kinds = INTERLOCK_KINDS.get() or {}
    trapped = [k for k in keys if kinds.get(k, "trapped_key") == "trapped_key"]  # a key, unless declared otherwise
    other = [k for k in keys if k not in trapped]  # electrical, mechanical, removable link: an interlock, no key
    if trapped:
        parts.append(_t("ann.locks", lang, keys=" ".join(trapped)))
    if other:
        parts.append(_t("ann.interlock", lang, keys=" ".join(other)))
    return ", ".join(parts)


def cell(field: str, column: dict[str, Any], lang: str = "en") -> str:
    """Value of a cell of the outgoing-feeder table.

    ``column``: {'leaf': final node, 'prot': feeder protection, 'cable': cable, 'rcd': upstream RCD}
    """
    leaf, prot, cable = column.get("leaf"), column.get("prot"), column.get("cable")
    rcd_node = column.get("rcd")
    if field == "label":
        return column.get("label") or ""
    if field == "ref":
        # tag of the feeder protection, else of the final node itself (spare way, IMD, busway tap-off...)
        if column.get("own_ref"):  # protected from upstream (sub-busbar way, busway tap-off): its own tag
            return column["own_ref"]
        return (prot.ref if prot is not None and prot.ref else _g(leaf, "ref")) or ""
    if field == "protection":
        if prot is None:
            return ""
        txt = protection_short(prot)
        sens = fmt_sensitivity(_g(prot, "idn_mA")) if _g(prot, "idn_mA") else ""
        if column.get("idn_column") and sens and txt.endswith(sens):  # the residual current has its own row
            txt = txt[:-len(sens)].strip()
        return txt
    if field == "in_A":
        src = prot if prot is not None else column.get("rated")  # no protection: the switching device
        return fmt(_g(src, "in_A"), " A") if src is not None and _g(src, "in_A") else ""
    if field == "curve":
        return _g(prot, "curve") or ""
    if field == "icn_kA":
        return fmt(_g(prot, "icn_kA"), " kA") if _g(prot, "icn_kA") else ""
    if field == "idn_mA":
        src = prot if _g(prot, "idn_mA") else rcd_node
        if src is None or not _g(src, "idn_mA"):
            return ""
        # 'type A', as beside the symbol: a bare letter after the sensitivity reads as a unit ('30 mA A')
        rcd_type = rcd_kind(src) if not column.get("rcd_type_column") else None  # else in its own row
        if NORTH_AMERICAN.get():
            rcd_type = rcd_kind(src)
        txt = fmt_sensitivity(_g(src, "idn_mA")) + (f" {rcd_type}" if rcd_type else "")
        # residual-current protection carried by a device upstream of the feeder (incomer, group RCD): marked
        return _t("cell.upstream", lang, value=txt) if src is rcd_node and column.get("rcd_upstream") else txt
    if field == "rcd_type":
        if NORTH_AMERICAN.get():
            src = prot if _g(prot, "idn_mA") else rcd_node
            return rcd_kind(src) if src is not None else ""
        src = prot if _g(prot, "rcd_type") else rcd_node
        return _g(src, "rcd_type") or ""
    if field == "poles":
        return _g(prot, "poles") or ""
    if field == "cable":
        return cable_text(cable)
    if field == "section_mm2":
        return fmt(cable.section_mm2, " mm²") if cable is not None and cable.section_mm2 else ""
    if field == "length_m":
        return fmt(cable.length_m, " m") if cable is not None and cable.length_m else ""
    if field == "p_kW":
        # one unit in a table row; in kW, what is below 1 kW to 2 significant digits ('0.83 kW', not '0.833 kW')
        power = (lambda kw: fmt(float(f"{kw:.2g}") if kw < 1 else kw, " kW")) if column.get("power_kw") else fmt_power
        p = _g(leaf, "p_kW")
        if not p and _g(leaf, "p_max_kW"):
            return f"≤ {power(_g(leaf, 'p_max_kW'))}"
        return power(p) if p else ""
    if field == "phase":
        ph = _g(leaf, "phase") or _g(prot, "phase")
        if not ph and (_g(prot, "poles") in THREE_PHASE_POLES or _g(leaf, "phases") == 3):
            ph = "L1L2L3"  # three-phase feeder
        return re.sub(r"(?<=\d)(?=L)", "-", ph) if ph else ""  # 'L1-L2-L3'
    if field == "room":
        return _g(leaf, "room") or ""
    if field == "points":
        pts = _g(leaf, "points")
        return _t("cell.points_one" if pts == 1 else "cell.points", lang, count=pts) if pts else ""
    # --- 1.2
    first = lambda name: next((v for v in (_g(leaf, name), _g(prot, name)) if v not in (None, "", [])), None)  # noqa: E731
    if field == "circuit":
        return first("circuit") or ""
    if field == "ib_A":
        v = first("ib_A")
        return fmt(v, " A") if v else ""
    if field == "cos_phi":
        v = first("cos_phi")
        return fmt(v) if v else ""
    if field == "count":
        v = first("count")
        return f"x {v}" if v else ""
    if field == "un_V":
        v = first("un_V")
        return fmt(v, " V") if v else ""
    if field == "frame_A":
        v = _g(prot, "frame_A")
        return fmt(v, " AF") if v else ""
    if field == "status":
        v = first("status")
        return _t(f"legend.status.{v}", lang) if v else ""
    if field in ("manufacturer", "part_number"):
        # the product of the feeder's device (its protection, else its switching device), else of the final node
        get = part_number if field == "part_number" else _manufacturer
        return next((v for v in (get(n) for n in (prot, column.get("rated"), leaf) if n is not None) if v), "")
    if field in ("icu_kA", "icw_kA"):
        src = prot if prot is not None else column.get("rated")
        v = _g(src, field)
        return fmt(v, " kA") if v else ""
    if field == "socket_type":
        return _g(leaf, "socket_type") or ""
    if cable is not None:
        if field == "cable_type":
            return cable.designation or ""
        if field == "cable_ref":
            return cable.ref or ""
        if field == "install":
            return cable.install or cable.raceway or ""
    return ""


CARTOUCHE_TITLES = {
    "fr": {
        "label": "Désignation", "ref": "Repère", "protection": "Protection", "in_A": "Calibre", "curve": "Courbe",
        "icn_kA": "PdC", "idn_mA": "Différentiel", "rcd_type": "Type diff.", "poles": "Pôles", "cable": "Câble (mm²)", "cable_awg": "Câble",
        "section_mm2": "Section", "length_m": "Longueur", "p_kW": "Puissance", "phase": "Phase", "room": "Local",
        "points": "Points", "circuit": "Circuit", "ib_A": "Ib", "cos_phi": "cos φ", "count": "Nombre",
        "un_V": "Tension", "frame_A": "Boîtier", "cable_type": "Type de câble", "cable_ref": "Repère câble",
        "install": "Mode de pose",
        "status": "État", "manufacturer": "Fabricant", "part_number": "Référence",
        "icu_kA": "Icu", "icw_kA": "Icw", "socket_type": "Type de prise",
    },
    "ru": {
        "label": "Наименование", "ref": "Обозначение", "protection": "Защита", "in_A": "Ном. ток", "curve": "Хар-ка",
        "icn_kA": "Откл. способн.", "idn_mA": "УЗО", "rcd_type": "Тип УЗО", "poles": "Полюса", "cable": "Кабель (мм²)", "cable_awg": "Кабель",
        "section_mm2": "Сечение", "length_m": "Длина", "p_kW": "Мощность", "phase": "Фаза", "room": "Помещение",
        "points": "Точки", "circuit": "Группа", "ib_A": "Ib", "cos_phi": "cos φ", "count": "Кол-во",
        "un_V": "Напряжение", "frame_A": "Корпус", "cable_type": "Марка кабеля", "cable_ref": "Обозн. кабеля",
        "install": "Способ прокладки",
        "status": "Состояние", "manufacturer": "Изготовитель", "part_number": "Артикул",
        "icu_kA": "Icu", "icw_kA": "Icw", "socket_type": "Тип розетки",
    },
    "zh": {
        "label": "名称", "ref": "编号", "protection": "保护", "in_A": "额定电流", "curve": "脱扣曲线", "icn_kA": "分断能力",
        "idn_mA": "IΔn", "rcd_type": "剩余电流类型", "poles": "极数", "cable": "电缆（mm²）", "cable_awg": "电缆",
        "section_mm2": "截面", "length_m": "长度", "p_kW": "功率", "phase": "相别", "room": "房间", "points": "点数",
        "circuit": "回路", "ib_A": "Ib", "cos_phi": "功率因数", "count": "数量", "un_V": "电压", "frame_A": "壳架",
        "cable_type": "电缆型号", "cable_ref": "电缆编号", "install": "敷设方式",
        "status": "状态", "manufacturer": "制造商", "part_number": "型号",
        "icu_kA": "Icu", "icw_kA": "Icw", "socket_type": "插座类型",
    },
    "es": {
        "label": "Descripción", "ref": "Designación", "protection": "Protección", "in_A": "Calibre", "curve": "Curva",
        "icn_kA": "P. de corte", "idn_mA": "Diferencial", "rcd_type": "Tipo dif.", "poles": "Polos",
        "cable": "Cable (mm²)", "cable_awg": "Cable", "section_mm2": "Sección", "length_m": "Longitud",
        "p_kW": "Potencia", "phase": "Fase", "room": "Local", "points": "Puntos", "circuit": "Circuito", "ib_A": "Ib",
        "cos_phi": "cos φ", "count": "Cant.", "un_V": "Tensión", "frame_A": "Caja", "cable_type": "Tipo de cable",
        "cable_ref": "Ref. cable", "install": "Mét. instalación",
        "status": "Estado", "manufacturer": "Fabricante", "part_number": "Referencia",
        "icu_kA": "Icu", "icw_kA": "Icw", "socket_type": "Tipo de toma",
    },
    "de": {
        "label": "Bezeichnung", "ref": "BMK", "protection": "Schutzorgan", "in_A": "Nennstrom", "curve": "Charakteristik",
        "icn_kA": "Schaltverm.", "idn_mA": "RCD", "rcd_type": "RCD-Typ", "poles": "Pole",
        "cable": "Leitung (mm²)", "cable_awg": "Leitung", "section_mm2": "Querschnitt", "length_m": "Länge",
        "p_kW": "Leistung", "phase": "Außenleiter", "room": "Raum", "points": "Auslässe", "circuit": "Stromkreis",
        "ib_A": "Ib", "cos_phi": "cos φ", "count": "Anz.", "un_V": "Spannung", "frame_A": "Baugröße",
        "cable_type": "Leitungstyp", "cable_ref": "Leitungs-BMK", "install": "Verlegeart",
        "status": "Status", "manufacturer": "Hersteller", "part_number": "Bestellnummer",
        "icu_kA": "Icu", "icw_kA": "Icw", "socket_type": "Steckdosentyp",
    },
    "pt": {
        "label": "Descrição", "ref": "Ident.", "protection": "Proteção", "in_A": "Corr. nominal",
        "curve": "Curva", "icn_kA": "Cap. interrupção", "idn_mA": "DR", "rcd_type": "Tipo DR", "poles": "Polos",
        "cable": "Cabo (mm²)", "cable_awg": "Cabo", "section_mm2": "Seção", "length_m": "Comprimento",
        "p_kW": "Potência", "phase": "Fase", "room": "Local", "points": "Pontos", "circuit": "Circuito", "ib_A": "Ib",
        "cos_phi": "cos φ", "count": "Qtd.", "un_V": "Tensão", "frame_A": "Carcaça", "cable_type": "Tipo de cabo",
        "cable_ref": "Ident. cabo", "install": "Mét. instalação",
        "status": "Situação", "manufacturer": "Fabricante", "part_number": "Referência",
        "icu_kA": "Icu", "icw_kA": "Icw", "socket_type": "Tipo de tomada",
    },
    "it": {
        "label": "Descrizione", "ref": "Sigla", "protection": "Protezione", "in_A": "In",
        "curve": "Curva", "icn_kA": "P.d.I.", "idn_mA": "Diff.", "rcd_type": "Tipo diff.", "poles": "Poli",
        "cable": "Cavo (mm²)", "cable_awg": "Cavo", "section_mm2": "Sezione", "length_m": "Lunghezza",
        "p_kW": "Potenza", "phase": "Fase", "room": "Locale", "points": "Punti", "circuit": "Circuito", "ib_A": "Ib",
        "cos_phi": "cos φ", "count": "Q.tà", "un_V": "Tensione", "frame_A": "Taglia", "cable_type": "Tipo cavo",
        "cable_ref": "Sigla cavo", "install": "Posa",
        "status": "Stato", "manufacturer": "Costruttore", "part_number": "Codice",
        "icu_kA": "Icu", "icw_kA": "Icw", "socket_type": "Tipo presa",
    },
    "pl": {
        "label": "Opis", "ref": "Oznaczenie", "protection": "Zabezpieczenie", "in_A": "In",
        "curve": "Charakt.", "icn_kA": "Zdolność wył.", "idn_mA": "RCD", "rcd_type": "Typ RCD",
        "poles": "Bieguny", "cable": "Przewód (mm²)", "cable_awg": "Przewód", "section_mm2": "Przekrój",
        "length_m": "Długość", "p_kW": "Moc", "phase": "Faza", "room": "Pomieszczenie", "points": "Punkty",
        "circuit": "Obwód", "ib_A": "Ib", "cos_phi": "cos φ", "count": "Liczba", "un_V": "Napięcie",
        "frame_A": "Obudowa", "cable_type": "Typ przewodu", "cable_ref": "Ozn. przewodu", "install": "Sposób ułożenia",
        "status": "Status", "manufacturer": "Producent", "part_number": "Nr katalogowy",
        "icu_kA": "Icu", "icw_kA": "Icw", "socket_type": "Typ gniazda",
    },
    "tr": {
        "label": "Açıklama", "ref": "Etiket", "protection": "Koruma", "in_A": "Anma akımı", "curve": "Eğri",
        "icn_kA": "Kesme kap.", "idn_mA": "KAKR", "rcd_type": "KAKR tipi", "poles": "Kutup",
        "cable": "Kablo (mm²)", "cable_awg": "Kablo", "section_mm2": "Kesit", "length_m": "Uzunluk",
        "p_kW": "Güç", "phase": "Faz", "room": "Mahal", "points": "Nokta", "circuit": "Devre", "ib_A": "Ib",
        "cos_phi": "cos φ", "count": "Adet", "un_V": "Gerilim", "frame_A": "Kasa", "cable_type": "Kablo tipi",
        "cable_ref": "Kablo etiketi", "install": "Döşeme şekli",
        "status": "Durum", "manufacturer": "Üretici", "part_number": "Ürün kodu",
        "icu_kA": "Icu", "icw_kA": "Icw", "socket_type": "Priz tipi",
    },
    "ja": {
        "label": "名称", "ref": "記号", "protection": "保護", "in_A": "定格電流", "curve": "特性", "icn_kA": "遮断容量",
        "idn_mA": "感度電流", "rcd_type": "ELB 形式", "poles": "極数", "cable": "ケーブル（mm²）", "cable_awg": "ケーブル",
        "section_mm2": "断面積", "length_m": "こう長", "p_kW": "容量", "phase": "相", "room": "室名", "points": "箇所",
        "circuit": "回路", "ib_A": "Ib", "cos_phi": "力率", "count": "数量", "un_V": "電圧", "frame_A": "AF",
        "cable_type": "ケーブル種別", "cable_ref": "ケーブル番号", "install": "布設方法",
        "status": "状態", "manufacturer": "メーカー", "part_number": "型番",
        "icu_kA": "Icu", "icw_kA": "Icw", "socket_type": "コンセント種別",
    },
    "nl": {
        "label": "Omschrijving", "ref": "Codering", "protection": "Beveiliging", "in_A": "Nominaal",
        "curve": "Karakteristiek", "icn_kA": "Uitsch.verm.", "idn_mA": "Aardlek", "rcd_type": "Type aardlek",
        "poles": "Polen", "cable": "Kabel (mm²)", "cable_awg": "Kabel", "section_mm2": "Doorsnede",
        "length_m": "Lengte", "p_kW": "Vermogen", "phase": "Fase", "room": "Ruimte", "points": "Punten",
        "circuit": "Groep", "ib_A": "Ib", "cos_phi": "Arbeidsfactor", "count": "Aantal", "un_V": "Spanning",
        "frame_A": "Frame", "cable_type": "Kabeltype", "cable_ref": "Kabelcodering", "install": "Installatiemethode",
        "status": "Status", "manufacturer": "Fabrikant", "part_number": "Artikelnummer",
        "icu_kA": "Icu", "icw_kA": "Icw", "socket_type": "Type contactdoos",
    },
    "hr": {
        "label": "Opis", "ref": "Oznaka", "protection": "Zaštita", "in_A": "In", "curve": "Karakt.",
        "icn_kA": "Prekidna moć", "idn_mA": "FID", "rcd_type": "Tip FID", "poles": "Polovi", "cable": "Kabel (mm²)",
        "cable_awg": "Kabel", "section_mm2": "Presjek", "length_m": "Duljina", "p_kW": "Snaga", "phase": "Faza",
        "room": "Prostorija", "points": "Točke", "circuit": "Strujni krug", "ib_A": "Ib", "cos_phi": "cos φ",
        "count": "Kom.", "un_V": "Napon", "frame_A": "Kućište", "cable_type": "Tip kabela",
        "cable_ref": "Oznaka kabela", "install": "Način polaganja",
        "status": "Status", "manufacturer": "Proizvođač", "part_number": "Kataloški broj",
        "icu_kA": "Icu", "icw_kA": "Icw", "socket_type": "Tip utičnice",
    },
    "sr": {
        "label": "Opis", "ref": "Oznaka", "protection": "Zaštita", "in_A": "In", "curve": "Karakt.",
        "icn_kA": "Prekidna moć", "idn_mA": "FID", "rcd_type": "Tip FID", "poles": "Polovi", "cable": "Kabl (mm²)",
        "cable_awg": "Kabl", "section_mm2": "Presek", "length_m": "Dužina", "p_kW": "Snaga", "phase": "Faza",
        "room": "Prostorija", "points": "Tačke", "circuit": "Strujno kolo", "ib_A": "Ib", "cos_phi": "cos φ",
        "count": "Kom.", "un_V": "Napon", "frame_A": "Kućište", "cable_type": "Tip kabla",
        "cable_ref": "Oznaka kabla", "install": "Način polaganja",
        "status": "Status", "manufacturer": "Proizvođač", "part_number": "Kataloški broj",
        "icu_kA": "Icu", "icw_kA": "Icw", "socket_type": "Tip utičnice",
    },
    "bs": {
        "label": "Opis", "ref": "Oznaka", "protection": "Zaštita", "in_A": "In", "curve": "Karakt.",
        "icn_kA": "Prekidna moć", "idn_mA": "FID", "rcd_type": "Tip FID", "poles": "Polovi", "cable": "Kabl (mm²)",
        "cable_awg": "Kabl", "section_mm2": "Presjek", "length_m": "Dužina", "p_kW": "Snaga", "phase": "Faza",
        "room": "Prostorija", "points": "Tačke", "circuit": "Strujni krug", "ib_A": "Ib", "cos_phi": "cos φ",
        "count": "Kom.", "un_V": "Napon", "frame_A": "Kućište", "cable_type": "Tip kabla",
        "cable_ref": "Oznaka kabla", "install": "Način polaganja",
        "status": "Status", "manufacturer": "Proizvođač", "part_number": "Kataloški broj",
        "icu_kA": "Icu", "icw_kA": "Icw", "socket_type": "Tip utičnice",
    },
    "en": {
        "label": "Description", "ref": "Tag", "protection": "Protection", "in_A": "Rating", "curve": "Curve",
        "icn_kA": "Breaking cap.", "idn_mA": "RCD", "rcd_type": "RCD type", "poles": "Poles", "cable": "Cable (mm²)", "cable_awg": "Cable",
        "section_mm2": "Section", "length_m": "Length", "p_kW": "Power", "phase": "Phase", "room": "Room",
        "points": "Points", "circuit": "Circuit", "ib_A": "Ib", "cos_phi": "Power factor", "count": "Qty",
        "un_V": "Voltage", "frame_A": "Frame", "cable_type": "Cable type", "cable_ref": "Cable tag",
        "install": "Raceway / method",
        "status": "Status", "manufacturer": "Manufacturer", "part_number": "Part number",
        "icu_kA": "Icu", "icw_kA": "Icw", "socket_type": "Socket type",
    },
}
CARTOUCHE_TITLES["sr-Cyrl"] = {k: cyrillic(v) for k, v in CARTOUCHE_TITLES["sr"].items()}
