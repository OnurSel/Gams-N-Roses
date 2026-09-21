"""Checks the GAMSPy optimum against an exhaustive search of every layout.

Run:  python -m pytest tests      (or: python tests/test_optimize_stage.py)
"""
import math
import random
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import optimize_stage as opt  # noqa: E402

N_SLOTS, N_CHOICES = len(opt.SLOT_IDS), len(opt.ITEMS) + 1  # choice 0 = empty slot


def all_affordable_layouts():
    """Every layout (row = item index per slot, 0 = empty) within budget."""
    grid = np.indices((N_CHOICES,) * N_SLOTS, dtype=np.int8).reshape(N_SLOTS, -1).T
    costs = np.array([0] + [it["cost"] for it in opt.ITEMS])
    return grid[costs[grid].sum(axis=1) <= opt.BUDGET]


LAYOUTS = all_affordable_layouts()


def contribution_table(angle):
    """[slot, choice] -> dB contribution at a compass angle."""
    table = np.zeros((N_SLOTS, N_CHOICES))
    for s, slot in enumerate(opt.SLOT_IDS):
        for i, item in enumerate(opt.ITEMS, start=1):
            table[s, i] = opt.item_contribution(item, opt.SLOT_ANGLES[slot], angle)
    return table


def gather(table):
    return table[np.arange(N_SLOTS), LAYOUTS].sum(axis=1)


def brute_force_best_db(stage):
    base = stage["data"]["maxDb"]  # read directly, not through the code under test
    feasible = np.ones(len(LAYOUTS), dtype=bool)
    for b in stage["data"]["nearby"]:
        dist, bearing = opt.building_geometry(b, stage["pos"])
        received = base - 20 * math.log10(dist) + gather(contribution_table(bearing))
        feasible &= received <= b["dbLimit"]
    if not feasible.any():
        return None
    aud = base - 20 * math.log10(opt.AUD_DIST) + gather(contribution_table(opt.AUD_ANGLE))
    return aud[feasible].max()


def random_stage(rng):
    """Same shape as js/main.js runOptimization() output."""
    pos = {"x": 2400, "y": 2400}
    nearby = []
    for _ in range(rng.randint(3, 40)):
        dist = rng.uniform(40, 600)
        ang = rng.uniform(0, 2 * math.pi)
        limit = rng.choice([35, 40, 45, 50, 55, 60, 65, 70])
        nearby.append({"type": "b", "dbLimit": limit, "dist": dist,
                       "allowed": limit + 20 * math.log10(dist),
                       "centerX": pos["x"] + dist * math.sin(ang),
                       "centerY": pos["y"] - dist * math.cos(ang)})
    max_db = math.floor(min(b["allowed"] for b in nearby) * 10) / 10
    return {"pos": pos, "data": {"maxDb": max_db, "nearby": nearby}}


def test_uses_stage_base_db():
    stage = random_stage(random.Random(1))
    assert opt.stage_base_db(stage) == stage["data"]["maxDb"]
    assert opt.stage_base_db({"pos": {}, "data": {}}) == opt.DEFAULT_BASE_DB


def test_empty_stage_has_no_violation_at_start():
    """main.js rounds maxDb down, so an empty stage never starts with a violation."""
    rng = random.Random(7)
    for _ in range(200):
        s = random_stage(rng)
        empty = {slot: None for slot in opt.SLOT_IDS}
        assert opt.count_violations(opt.stage_base_db(s), s["data"]["nearby"], s["pos"], empty) == 0


def test_gamspy_matches_exhaustive_search():
    rng = random.Random(2026)
    for _ in range(25):
        stage = random_stage(rng)
        result = opt.optimize(stage)
        best = brute_force_best_db(stage)
        assert result["violations"] == 0
        assert result["spent"] <= opt.BUDGET
        assert abs(result["audience_db"] - round(best, 2)) < 0.011, (result, best)


if __name__ == "__main__":
    test_uses_stage_base_db()
    test_empty_stage_has_no_violation_at_start()
    test_gamspy_matches_exhaustive_search()
    print("all tests passed")
