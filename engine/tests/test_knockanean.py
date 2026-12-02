"""Knockanean NS (OPW), Crean's December 2026 test pack: two floors measured
into one Callidus job, one sheet each. Needs the fixtures (PREMEASURE_FIXTURES);
the pure helpers are tested without them."""

import copy
import dataclasses
import os
from pathlib import Path

import pytest

from premeasure_engine.drawing.products import spec_ref, suggest_materials
from premeasure_engine.drawing.rooms import CODE, _delta_e

ROOT = os.environ.get("PREMEASURE_FIXTURES")
needs_fixtures = pytest.mark.skipif(not ROOT, reason="PREMEASURE_FIXTURES not set")


def test_spec_refs_and_room_numbers():
    assert spec_ref("M50/150/FT-02 Noraplan Stone (or E/A) 2mm") == "M50/150/FT02"
    assert spec_ref("M50/150/FT01 03 2mm Rubber Flooring") == "M50/150/FT01"
    assert spec_ref("N10/300 Entrance matting") == "N10/300"
    assert spec_ref("Colour Option 02 - XXXX") is None
    for tag in ("00-01", "01-21", "G01", "PS-01-27"):
        assert CODE.match(tag), tag
    for not_tag in ("72.84", "1", "2026"):
        assert not CODE.match(not_tag), not_tag
    assert _delta_e((176, 179, 179), (186, 185, 180)) < 5 < _delta_e((253, 245, 230), (245, 245, 242))


def test_colour_options_pair_with_numbered_products():
    from premeasure_engine.drawing.legend import LegendEntry

    def e(n, text):
        return LegendEntry(kind="floor", number=n, heading="", description=text, fill=(1, 2, 3), hatch=[])

    entries = [e(1, "M50/150/FT-02 Noraplan Stone (or E/A) 2mm"), e(2, "M50/150/FT-01 Colour Option 01 - XXXX"),
               e(3, "Colour Option 02 - XXXX"), e(4, "Colour Option 09 - XXXX"), e(5, "M10/17 Epoxy paint")]
    products = ["M50/150/FT-02 Noraplan Stone 2mm", "M50/150/FT01 01 2mm Signa", "M50/150/FT01 02 2mm Signa"]
    got = {s.legend_code: s.material for s in suggest_materials(entries, products)}
    assert got["FF1"] == products[0] and got["FF2"] == products[1] and got["FF3"] == products[2]
    assert got["FF4"] is None and got["FF5"] is None  # no product 09, and epoxy is not Crean's


@needs_fixtures
def test_knockanean_both_floors_against_creans_combined_job(tmp_path):
    from premeasure_engine.callidus import read_est
    from premeasure_engine.premeasure import analyse, write_outputs
    from premeasure_engine.roundtrip import compare_jobs

    folder = Path(ROOT) / "knockanean"
    est = next(folder.glob("*.est"))
    cb = next((Path(ROOT) / "cashel").glob("*.CalBack"))  # the writer needs a one-sheet template
    final = read_est(est)
    split = 84.0994  # Crean's job holds L00 then L01, side by side
    for k, (pdf, floor_min) in enumerate((("CAE-MB-L00-DR-OPW-AR-5001.pdf", 0.96), ("CAE-MB-L01-DR-OPW-AR-5003.pdf", 0.93))):
        a = analyse(folder / pdf, est)
        floors = {f.code: f.suggestion for f in a.finishes if f.kind == "floor"}
        assert sum(1 for s in floors.values() if s) == 14  # every finish but the epoxy paint (not Crean's)
        assert sum(1 for r in a.rooms if r.codes) >= 8  # room numbers like 00-01 are read (none were before)
        if k == 0:  # L00's main grey is a shade off the legend's: measured, flagged
            assert a.report["near_colours"]["FF9"] > 500
        out = write_outputs(a, est, cb, {c: p for c, p in floors.items() if p}, {}, tmp_path / str(k), str(k))
        part = copy.copy(final)
        part.rooms = [dataclasses.replace(r, vertices=[(x - split * k, y) for x, y in r.vertices])
                      for r in final.rooms if (min(x for x, _ in r.vertices) >= split) == bool(k)]
        c = compare_jobs(read_est(out.est), part)
        assert c.outline_agreement > floor_min
        assert abs(c.area_ours / c.area_final - 1) < 0.07


@needs_fixtures
def test_two_sheet_background_rebuilds_creans_file_exactly(tmp_path):
    from premeasure_engine.callidus.calback_reader import read_calback
    from premeasure_engine.callidus.calback_writer import write_calback_sheets

    theirs = next((Path(ROOT) / "knockanean").glob("*.CalBack"))
    data = theirs.read_bytes()
    sheets = [(data[s.tiff_offset:s.tiff_offset + s.tiff_length], (s.x_left, s.y_top, s.x_right, s.y_bottom))
              for s in read_calback(theirs).sheets]
    template = next((Path(ROOT) / "cashel").glob("*.CalBack"))
    out = write_calback_sheets(template, Path(tmp_path) / "rebuilt.CalBack", sheets)
    assert out.read_bytes() == data


@needs_fixtures
def test_knockanean_as_one_job_like_creans(tmp_path):
    from premeasure_engine.callidus import read_est
    from premeasure_engine.callidus.calback_reader import read_calback
    from premeasure_engine.premeasure import Part, analyse, write_combined
    from premeasure_engine.roundtrip import compare_jobs

    folder = Path(ROOT) / "knockanean"
    est = next(folder.glob("*.est"))
    parts = []
    for pdf in ("CAE-MB-L00-DR-OPW-AR-5001.pdf", "CAE-MB-L01-DR-OPW-AR-5003.pdf"):
        a = analyse(folder / pdf, est)
        parts.append(Part(a, {f.code: f.suggestion for f in a.finishes if f.kind == "floor" and f.suggestion}, {}))
    out = write_combined(parts, est, next((Path(ROOT) / "cashel").glob("*.CalBack")), tmp_path, "Knockanean")
    ours, theirs = read_calback(out.calback).sheets, read_calback(next(folder.glob("*.CalBack"))).sheets
    assert [(round(s.x_left, 3), round(s.x_right, 3)) for s in ours] == [
        (round(s.x_left, 3), round(s.x_right, 3)) for s in theirs]
    assert len(out.more_reviews) == 1
    c = compare_jobs(read_est(out.est), read_est(est))  # the whole job, no splitting by floor
    assert c.outline_agreement > 0.95
    assert abs(c.area_ours / c.area_final - 1) < 0.03
