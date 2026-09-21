"""Optimal stage equipment layout with GAMSPy (MIP).

The acoustic model mirrors js/stage.js exactly, so the optimum is computed
for the same game the player plays:

    received dB at angle a = base_db + sum(item contributions at a) - 20*log10(dist)

where base_db is the stage's `maxDb` from the map screen (js/main.js).
"""
import math
import os
import sys

if sys.platform == "win32":
    # Since Python 3.8, Windows no longer searches PATH for the dependencies of
    # extension DLLs. Without this, GAMSPy fails with
    # "Could not load shared library ...gmdcclib64.dll".
    try:
        import gamspy_base

        os.add_dll_directory(gamspy_base.directory)
    except (ImportError, AttributeError, OSError):
        pass

try:
    from gamspy import Container, Equation, Model, ModelStatus, Options, Parameter, Sense, Set, Sum, Variable

    GAMSPY_AVAILABLE = True
except ImportError:
    GAMSPY_AVAILABLE = False


DEFAULT_BASE_DB = 92.0
AUD_DIST = 50.0
AUD_ANGLE = 180.0
BUDGET = 1200
# JS counts a building as violated when received > limit; keep the solver a hair
# below the limit so floating-point tolerance can never produce a "violation".
LIMIT_EPS = 1e-6

SLOT_ANGLES = {"N": 0, "NE": 45, "E": 90, "SE": 135, "S": 180, "SW": 225, "W": 270, "NW": 315}
SLOT_IDS = ["NW", "N", "NE", "W", "E", "SW", "S", "SE"]

# Same values as ITEMS in js/stage.js.
ITEMS = [
    {"id": "line_array", "type": "speaker", "magnitude": 14, "spread": 22, "cost": 300},
    {"id": "fill_speaker", "type": "speaker", "magnitude": 7, "spread": 55, "cost": 150},
    {"id": "subwoofer", "type": "speaker", "magnitude": 5, "spread": 180, "cost": 200},
    {"id": "barrier", "type": "barrier", "magnitude": -18, "spread": 50, "cost": 250},
    {"id": "absorber", "type": "barrier", "magnitude": -10, "spread": 32, "cost": 100},
    {"id": "reflector", "type": "hybrid", "magnitude": -9, "spread": 45, "cost": 350,
     "reflect_magnitude": 5, "reflect_spread": 40},
]
ITEMS_BY_ID = {item["id"]: item for item in ITEMS}

OK_STATUSES = (
    {ModelStatus.OptimalGlobal, ModelStatus.OptimalLocal}
    if GAMSPY_AVAILABLE else set()
)


class InfeasibleStage(Exception):
    """No layout keeps every nearby building within its limit."""


def angular_diff(a, b):
    return abs(((a - b) + 180) % 360 - 180)


def item_contribution(item, slot_angle, target_angle):
    diff = angular_diff(target_angle, slot_angle)
    effect = item["magnitude"] * math.exp(-(diff ** 2) / (2 * item["spread"] ** 2))
    if item["type"] == "hybrid":
        refl_diff = angular_diff(target_angle, AUD_ANGLE)
        effect += item["reflect_magnitude"] * math.exp(-(refl_diff ** 2) / (2 * item["reflect_spread"] ** 2))
    return effect


def stage_base_db(stage_data):
    max_db = stage_data.get("data", {}).get("maxDb")
    return float(max_db) if max_db is not None else DEFAULT_BASE_DB


def building_geometry(building, stage_pos):
    """(distance, compass bearing in degrees) from the stage to the building."""
    dx = building["centerX"] - stage_pos["x"]
    dy = building["centerY"] - stage_pos["y"]
    return math.hypot(dx, dy), (math.degrees(math.atan2(dx, -dy)) + 360) % 360


def modifier_at(angle, placement):
    return sum(item_contribution(item, SLOT_ANGLES[slot], angle) for slot, item in placement.items() if item)


def audience_db(base_db, placement):
    return base_db + modifier_at(AUD_ANGLE, placement) - 20 * math.log10(AUD_DIST)


def count_violations(base_db, buildings, stage_pos, placement):
    violations = 0
    for b in buildings:
        dist, bearing = building_geometry(b, stage_pos)
        received = 999.0 if dist < 1 else base_db + modifier_at(bearing, placement) - 20 * math.log10(dist)
        violations += received > b["dbLimit"]
    return violations


def calculate_crowd(base_db, buildings, stage_pos, placement):
    base_crowd = max(0, math.floor((audience_db(base_db, placement) - 50) * 450))
    penalty = count_violations(base_db, buildings, stage_pos, placement) * 2500
    return max(0, base_crowd - penalty)


def solve_placement(stage_data):
    """
    x[s, i] = 1 if item i goes to slot s.

    max   audience dB
    s.t.  at most one item per slot
          total cost <= budget
          every nearby building stays within its dB limit

    With no violations allowed (the game requires this too), the crowd score is
    a monotone function of audience dB, so this maximizes the crowd.
    """
    if not GAMSPY_AVAILABLE:
        raise RuntimeError("GAMSPy is not installed. Run: pip install gamspy")

    base_db = stage_base_db(stage_data)
    stage_pos = stage_data["pos"]
    buildings = [b for b in stage_data["data"]["nearby"] if building_geometry(b, stage_pos)[0] >= 1]
    geometry = [building_geometry(b, stage_pos) for b in buildings]
    bnames = [f"b{j}" for j in range(len(buildings))]

    m = Container()
    S = Set(m, "S", records=SLOT_IDS)
    I = Set(m, "I", records=[it["id"] for it in ITEMS])
    B = Set(m, "B", records=bnames)

    cost = Parameter(m, "cost", domain=I, records=[(it["id"], it["cost"]) for it in ITEMS])
    aud = Parameter(m, "aud", domain=[S, I], records=[
        (s, it["id"], item_contribution(it, SLOT_ANGLES[s], AUD_ANGLE)) for s in SLOT_IDS for it in ITEMS
    ])
    bldg = Parameter(m, "bldg", domain=[S, I, B], records=[
        (s, it["id"], name, item_contribution(it, SLOT_ANGLES[s], bearing))
        for s in SLOT_IDS for it in ITEMS for name, (_, bearing) in zip(bnames, geometry)
    ])
    # dB headroom of each building before any equipment is placed
    headroom = Parameter(m, "headroom", domain=B, records=[
        (name, b["dbLimit"] - LIMIT_EPS - (base_db - 20 * math.log10(dist)))
        for name, b, (dist, _) in zip(bnames, buildings, geometry)
    ])

    x = Variable(m, "x", domain=[S, I], type="binary")
    aud_db = Variable(m, "aud_db")

    define_aud = Equation(m, "define_aud")
    define_aud[...] = aud_db == base_db - 20 * math.log10(AUD_DIST) + Sum((S, I), aud[S, I] * x[S, I])
    one_per_slot = Equation(m, "one_per_slot", domain=S)
    one_per_slot[S] = Sum(I, x[S, I]) <= 1
    budget = Equation(m, "budget")
    budget[...] = Sum((S, I), cost[I] * x[S, I]) <= BUDGET
    equations = [define_aud, one_per_slot, budget]
    if buildings:
        limit = Equation(m, "limit", domain=B)
        limit[B] = Sum((S, I), bldg[S, I, B] * x[S, I]) <= headroom[B]
        equations.append(limit)

    model = Model(m, "stage_optimizer", equations=equations, problem="MIP",
                  sense=Sense.MAX, objective=aud_db)
    # gap 0: prove the optimum instead of stopping at the default 0.01% gap
    model.solve(options=Options(relative_optimality_gap=0, absolute_optimality_gap=0))

    if model.status not in OK_STATUSES:
        if model.status in (ModelStatus.IntegerInfeasible, ModelStatus.InfeasibleGlobal,
                            ModelStatus.InfeasibleLocal, ModelStatus.InfeasibleNoSolution):
            raise InfeasibleStage("No equipment layout keeps every nearby building within its limit.")
        raise RuntimeError(f"GAMSPy could not solve the model (status: {model.status.name}).")

    chosen = x.records[x.records["level"] > 0.5]
    placement = {slot: None for slot in SLOT_IDS}
    for slot, item_id in zip(chosen["S"], chosen["I"]):
        placement[slot] = ITEMS_BY_ID[item_id]
    return placement


def optimize(stage_data):
    """Called by api_server.py. Returns the optimal layout and its scores."""
    placement = solve_placement(stage_data)

    base_db = stage_base_db(stage_data)
    buildings = stage_data["data"]["nearby"]
    stage_pos = stage_data["pos"]
    adb = audience_db(base_db, placement)
    crowd = calculate_crowd(base_db, buildings, stage_pos, placement)
    spent = sum(item["cost"] for item in placement.values() if item)

    return {
        "placement": {slot: (item["id"] if item else None) for slot, item in placement.items()},
        "audience_db": round(adb, 2),
        "violations": count_violations(base_db, buildings, stage_pos, placement),
        "estimated_crowd": crowd,
        "spent": spent,
        "remaining_budget": BUDGET - spent,
        "stage_pos": stage_pos,
        "method": "GAMSPy MIP",
    }
