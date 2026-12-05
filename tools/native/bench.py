# -*- coding: utf-8 -*-
"""Host benchmark + correctness harness for offh_math (see offh_math.c).

Runs on Python 3 in WSL against the x86_64 .so build.  The client itself is
Python 2.6/32-bit and loads the .dll; absolute numbers will differ there, so
the in-game PERF counters remain the final judge.  What this harness proves:

  1. The C candidate pre-filter is byte-identical to the Python logic it
     replaces (the real spotting.py from the mod is used as the oracle).
  2. What the call costs, including the SoA buffer fill that the integration
     has to pay every frame.

Nothing here writes into the game directory.
"""

import ctypes
import os
import random
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
MOD_DIR = ('/mnt/d/Games/wot/res_mods/0.8.2/scripts/client/gui/mods/'
           'offhangar')
sys.path.insert(0, MOD_DIR)
import spotting  # noqa: E402  (deliberately BigWorld-free)

LIB = ctypes.CDLL(os.path.join(HERE, 'offh_math.so'))

MAX_ENTITIES = LIB.offh_max_entities()
MAX_CANDIDATES = LIB.offh_max_candidates()
print('offh_math version=%d max_entities=%d max_candidates=%d'
      % (LIB.offh_math_version(), MAX_ENTITIES, MAX_CANDIDATES))

C_FLOAT = ctypes.c_float
C_INT = ctypes.c_int
C_UCHAR = ctypes.c_ubyte
C_SCHAR = ctypes.c_byte

LIB.offh_contact_candidates_mt.restype = C_INT
LIB.offh_contact_candidates_mt.argtypes = [
    ctypes.POINTER(C_FLOAT), ctypes.POINTER(C_SCHAR),
    ctypes.POINTER(C_UCHAR), ctypes.POINTER(C_FLOAT), C_INT,
    ctypes.POINTER(C_INT), ctypes.POINTER(C_FLOAT), C_INT, C_INT,
    C_FLOAT, C_FLOAT,
    ctypes.POINTER(C_INT), ctypes.POINTER(C_FLOAT),
    ctypes.POINTER(C_UCHAR), ctypes.POINTER(C_INT),
]
LIB.offh_contact_candidates.restype = C_INT
LIB.offh_contact_candidates.argtypes = [
    ctypes.POINTER(C_FLOAT), ctypes.POINTER(C_SCHAR),
    ctypes.POINTER(C_UCHAR), ctypes.POINTER(C_FLOAT), C_INT,
    C_INT, C_FLOAT, C_FLOAT, C_FLOAT,
    ctypes.POINTER(C_INT), ctypes.POINTER(C_FLOAT), ctypes.POINTER(C_UCHAR),
]

PROX = spotting.PROXIMITY_SPOT_DISTANCE
FOLIAGE_BONUS = 0.60
TARGETS_PER_FRAME = 4


class FakeMock(object):
    """Stands in for the mod's _MockVeh: attribute access, not array slots."""

    __slots__ = ('position', 'team', 'alive', 'view_range')

    def __init__(self, x, y, z, team, alive, view_range):
        self.position = (x, y, z)
        self.team = team
        self.alive = alive
        self.view_range = view_range


class FakeEntry(dict):
    """Mirrors the per-entity dict built by _offh_ai_refresh_contacts."""
    pass


def make_battle(n_entities, rng):
    entities = []
    for i in range(n_entities):
        entities.append(FakeMock(
            rng.uniform(-400.0, 400.0), rng.uniform(0.0, 60.0),
            rng.uniform(-400.0, 400.0),
            1 if i % 2 == 0 else 2,
            1 if rng.random() > 0.10 else 0,
            rng.uniform(250.0, 450.0)))
    camo = [rng.uniform(0.0, 0.55) for _ in range(n_entities)]
    return entities, camo


# ---------------------------------------------------------------- Python ref
def python_prefilter(entities, camo, living, targets):
    """Exact port of the offline_battle.py candidate pre-filter (no engine)."""
    out = []
    for t in targets:
        target = entities[t]
        observing_team = 2 if target.team == 1 else 1
        target_camo = camo[t]
        observer_distances = []
        for i in living:
            observer = entities[i]
            if observer.team != observing_team:
                continue
            dx = target.position[0] - observer.position[0]
            dz = target.position[2] - observer.position[2]
            distance_sq = dx * dx + dz * dz
            if distance_sq > 250000.0:
                continue
            observer_distances.append((distance_sq, i))
        observer_distances.sort(key=lambda item: item[0])
        picked = []
        for distance_sq, i in observer_distances:
            if distance_sq <= PROX ** 2:
                picked.append((i, distance_sq, 1))
                continue
            bound = spotting.foliage_visibility_bound(
                distance_sq, entities[i].view_range, target_camo,
                FOLIAGE_BONUS)
            if bound is False:
                continue
            picked.append((i, distance_sq, 1 if bound is True else 2))
        out.append(picked)
    return out


# ------------------------------------------------------------------- C path
class NativeMath(object):
    """Reusable SoA buffers, exactly what the in-game integration would hold."""

    def __init__(self, n_entities):
        self.n = n_entities
        self.pos = (C_FLOAT * (n_entities * 3))()
        self.team = (C_SCHAR * n_entities)()
        self.alive = (C_UCHAR * n_entities)()
        self.view = (C_FLOAT * n_entities)()
        self.camo = (C_FLOAT * n_entities)()
        self.targets = (C_INT * TARGETS_PER_FRAME)()
        self.tcamo = (C_FLOAT * TARGETS_PER_FRAME)()
        self.out_idx = (C_INT * (TARGETS_PER_FRAME * MAX_CANDIDATES))()
        self.out_d2 = (C_FLOAT * (TARGETS_PER_FRAME * MAX_CANDIDATES))()
        self.out_flag = (C_UCHAR * (TARGETS_PER_FRAME * MAX_CANDIDATES))()
        self.out_count = (C_INT * TARGETS_PER_FRAME)()

    def fill(self, entities, camo):
        """Per-frame marshalling cost: attribute reads -> flat buffers."""
        pos = self.pos
        team = self.team
        alive = self.alive
        view = self.view
        camo_buf = self.camo
        for i, e in enumerate(entities):
            p = e.position
            j = i * 3
            pos[j] = p[0]
            pos[j + 1] = p[1]
            pos[j + 2] = p[2]
            team[i] = e.team
            alive[i] = e.alive
            view[i] = e.view_range
            camo_buf[i] = camo[i]

    def run(self, targets, threads):
        tbuf = self.targets
        tcamo = self.tcamo
        camo = self.camo
        for slot, t in enumerate(targets):
            tbuf[slot] = t
            tcamo[slot] = camo[t]
        total = LIB.offh_contact_candidates_mt(
            self.pos, self.team, self.alive, self.view, self.n,
            tbuf, tcamo, len(targets), threads,
            C_FLOAT(PROX), C_FLOAT(FOLIAGE_BONUS),
            self.out_idx, self.out_d2, self.out_flag, self.out_count)
        if total < 0:
            raise RuntimeError('offh_contact_candidates_mt -> %d' % total)
        result = []
        for slot in range(len(targets)):
            count = self.out_count[slot]
            base = slot * MAX_CANDIDATES
            result.append([(self.out_idx[base + k], self.out_d2[base + k],
                            self.out_flag[base + k]) for k in range(count)])
        return result


# ------------------------------------------------------------- correctness
def check_correctness(trials=200, n_entities=31):
    rng = random.Random(20261001)
    mismatches = 0
    checked = 0
    for _ in range(trials):
        entities, camo = make_battle(n_entities, rng)
        living = [i for i, e in enumerate(entities) if e.alive]
        native = NativeMath(n_entities)
        native.fill(entities, camo)
        for _frame in range(6):
            order = sorted(range(n_entities))
            cursor = rng.randrange(n_entities)
            order = order[cursor:] + order[:cursor]
            targets = order[:TARGETS_PER_FRAME]
            ref = python_prefilter(entities, camo, living, targets)
            got = native.run(targets, 1)
            for slot, t in enumerate(targets):
                checked += 1
                a = [(i, int(f)) for (i, _d, f) in ref[slot]]
                b = [(i, int(f)) for (i, _d, f) in got[slot]]
                if a != b:
                    mismatches += 1
                    if mismatches <= 3:
                        print('MISMATCH target=%d\n  py=%s\n  c =%s'
                              % (t, a[:8], b[:8]))
                # distances must agree to float32 precision
                for (i1, d1, _f1), (i2, d2, _f2) in zip(ref[slot], got[slot]):
                    if i1 != i2 or abs(d1 - d2) > max(1e-2, d1 * 1e-5):
                        mismatches += 1
    # multithreaded path must be identical to the single-threaded one
    rng = random.Random(7)
    entities, camo = make_battle(n_entities, rng)
    native = NativeMath(n_entities)
    native.fill(entities, camo)
    targets = list(range(TARGETS_PER_FRAME))
    single = native.run(targets, 1)
    for threads in (2, 3, 4, 8):
        multi = native.run(targets, threads)
        if [[(i, f) for i, _d, f in s] for s in single] != \
           [[(i, f) for i, _d, f in s] for s in multi]:
            mismatches += 1
            print('MISMATCH threads=%d differs from threads=1' % threads)
    print('correctness: %d target-frames checked, %d mismatches'
          % (checked, mismatches))
    return mismatches == 0


# ---------------------------------------------------------------- benchmark
def benchmark(frames=1000, n_entities=31, threads_list=(1, 2, 4, 8)):
    rng = random.Random(4242)
    entities, camo = make_battle(n_entities, rng)
    living = [i for i, e in enumerate(entities) if e.alive]
    native = NativeMath(n_entities)

    # rotating cursor exactly like the mod: 4 targets per frame out of n
    frames_targets = []
    order = sorted(range(n_entities))
    cursor = 0
    for _ in range(frames):
        rot = order[cursor:] + order[:cursor]
        frames_targets.append(rot[:TARGETS_PER_FRAME])
        cursor = (cursor + TARGETS_PER_FRAME) % n_entities

    def time_python():
        t0 = time.perf_counter()
        for targets in frames_targets:
            python_prefilter(entities, camo, living, targets)
        return (time.perf_counter() - t0) * 1000.0 / frames

    def time_fill():
        t0 = time.perf_counter()
        for _ in range(frames):
            native.fill(entities, camo)
        return (time.perf_counter() - t0) * 1000.0 / frames

    def time_c(threads):
        t0 = time.perf_counter()
        for targets in frames_targets:
            native.run(targets, threads)
        return (time.perf_counter() - t0) * 1000.0 / frames

    py = time_python()
    fill = time_fill()
    print('entities=%d targets/frame=%d frames=%d' %
          (n_entities, TARGETS_PER_FRAME, frames))
    print('  python prefilter      : %6.3f ms/frame' % py)
    print('  SoA buffer fill       : %6.3f ms/frame' % fill)
    results = {}
    for threads in threads_list:
        c = time_c(threads)
        results[threads] = c
        print('  C (%d thread%s)%s: %6.3f ms/frame   net vs python: %+6.3f ms'
              % (threads, 's' if threads > 1 else ' ' * 1,
                 ' ' * (8 - len(str(threads))), c, py - (c + fill)))
    return py, fill, results


if __name__ == '__main__':
    ok = check_correctness()
    print()
    benchmark()
    print()
    print('scaling with entity count (C, 4 threads vs python):')
    for n in (16, 31, 60):
        benchmark(frames=400, n_entities=n, threads_list=(1, 4))
        print()
    sys.exit(0 if ok else 1)
