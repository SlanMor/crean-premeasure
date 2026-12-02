"""Suggest which Callidus material matches each legend finish.

Architects and Crean describe the same product differently ("FLOOR FINISH
TYPE 13: ... MARMOLEUM CONCRETE. COLOUR NEPTUNE 3756" against "FF8 - Forbo
Concrete Neptune 3756"), and the numbering differs. Product codes and colour
names are what they share, so those are matched. This only suggests: the
estimator confirms the mapping during project setup.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

STOP = {
    "THICKNESS", "COLOUR", "COLOR", "FORBO", "ALTRO", "FLOORING", "CLASS", "SLIP", "RESISTANCE", "SAFETY",
    "MARMOLEUM", "CONCRETE", "FRESCO", "WALTON", "AQUARIUS", "CLASSIC", "WITH", "FROM", "TYPE", "FLOOR",
    "FINISH", "THE", "AND", "TO", "OR", "EQUIVALENT", "GRIP", "RANGE",
}


def _tokens(text: str) -> tuple[set[str], set[str]]:
    t = text.upper()
    codes = set(re.findall(r"\b[A-Z]*\d{4,}[A-Z0-9]*\b", t))
    parts = re.findall(r"[A-Z]+", t)
    # PDFs sometimes split a word ("G rey"): rejoin a lone letter with the word after it
    joined = [a + b for a, b in re.findall(r"\b([A-Z]) ([A-Z]{2,})\b", t)]
    words = {w for w in parts + joined if len(w) >= 4 and w not in STOP}
    return codes, words


@dataclass
class Suggestion:
    legend_code: str
    material: str | None
    score: float
    why: str


def _norm(code: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", code.upper())


SPEC = re.compile(r"\b([A-Z]\d{2}/\d{2,3}(?:/[A-Z]{1,3}-?\d{1,3})?)\b")
OPTION = re.compile(r"\bOPTION\s*0*(\d{1,2})\b")


def spec_ref(text: str) -> str | None:
    """The specification clause a description or product name starts from
    (NBS style: M50/150/FT-02, N10/300), with dashes dropped (FT-01 = FT01)."""
    m = SPEC.search(text.upper())
    return m.group(1).replace("-", "") if m else None


def _by_spec(entries, material_names: list[str]) -> dict[str, tuple[str, str]]:
    """Legend finish -> product, where both name the same specification clause
    (Knockanean: "M50/150/FT-02 Noraplan Stone..." and Crean's "M50/150/FT-02
    Noraplan Stone 2mm"). Colour options listed under a clause ("Colour Option
    03") take that clause, and pair with the product numbered the same
    ("M50/150/FT01 03 ..."). Only a single match counts."""
    products: dict[str, list[str]] = {}
    for name in material_names:
        ref = spec_ref(name)
        if ref:
            products.setdefault(ref, []).append(name)
    out, last = {}, None
    for e in sorted(entries, key=lambda e: e.number):
        ref = spec_ref(e.description)
        option = OPTION.search(e.description.upper())
        if ref is None and option and last:
            ref = last
        if ref is None:
            continue
        last = ref
        hits = products.get(ref, [])
        if option and len(hits) > 1:
            n = int(option.group(1))
            hits = [h for h in hits if re.match(rf"\s*0*{n}\b", SPEC.split(h.upper(), 1)[-1])]
        if len(hits) == 1:
            out[e.code] = (hits[0], ref + (f" option {int(option.group(1)):02d}" if option else ""))
    return out


def suggest_materials(entries, material_names: list[str]) -> list[Suggestion]:
    out = []
    spec = _by_spec(entries, material_names)
    siblings: dict[str, list[tuple[str, set[str]]]] = {}
    for e in entries:
        b = _norm(e.code.split(" (")[0])
        siblings.setdefault(b, []).append((e.code, _tokens(e.description)[1]))
    all_codes = set().union(*(_tokens(e.description)[0] for e in entries)) if entries else set()
    for e in entries:
        if e.code in spec:
            name, why = spec[e.code]
            out.append(Suggestion(e.code, name, 10.0, f"same specification clause {why}"))
            continue
        codes, words = _tokens(e.description)
        base = _norm(e.code.split(" (")[0])
        shared = len(siblings.get(base, [])) > 1
        others: set[str] = set()
        if shared:
            # one code, several colours: only the words that tell the siblings apart count,
            # and a product carrying another sibling's word (DARK for the LIGHT one) is out
            others = set().union(*(w for c, w in siblings[base] if c != e.code)) - words
            words = words - set.intersection(*(w for _, w in siblings[base]))
        best = (0.0, None, "")
        # products whose product number the description names: if there are any, a
        # matching finish code alone does not outweigh them (contractors renumber)
        named = {n for n in material_names if codes & _tokens(n)[0]}
        for name in material_names:
            mc, mw = _tokens(name)
            shared_codes = codes & mc
            # also allow a code that starts with the other (386635 vs 3866)
            loose = {a for a in codes for b in mc if a != b and (a.startswith(b) or b.startswith(a)) and min(len(a), len(b)) >= 4}
            shared_words = words & mw
            if mw & others:
                continue
            if (mc & (all_codes - codes)) and not shared_codes:
                continue  # its product number is written against another finish on this legend
            score = 3 * len(shared_codes) + 1.5 * len(loose) + len(shared_words)
            lead = _norm(name.split(" ", 1)[0])
            # product numbers on both sides that disagree outweigh a matching finish code
            # (a contractor may number its finishes differently from the architect)
            clash = bool(codes and mc and not (shared_codes or loose)) or bool(named and name not in named)
            if e.custom_code and lead == base and clash:
                score = 0
            elif e.custom_code and lead == base and (not shared or shared_words):
                # the drawing's own finish code starts the material name (F1-E / "F1E - ...")
                score += 6
            elif e.custom_code and lead == base and shared:
                score = 0  # same code, different colour: never pick on the code alone
            if score > best[0]:
                code = e.code.split(" (")[0]
                why = ", ".join(sorted(shared_codes | loose | shared_words | ({code} if lead == base else set())))
                best = (score, name, why)
        out.append(Suggestion(e.code, best[1], best[0], best[2]))
    return out
