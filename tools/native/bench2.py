# -*- coding: utf-8 -*-
"""Faithful-cost variant: the real mod code walks *dicts*, not tuples.

bench.py used attribute objects, which flatters Python.  This harness builds
the same dict entries that _offh_ai_refresh_contacts() builds (id/team/
position/_spot_view_range/...) and runs the real code shape, so the Python
side of the comparison matches what the 0.8.2 client actually pays (modulo
Python 2.6 being slower still).
"""

import random
import sys
import time

import bench
from bench import (FOLIAGE_BONUS, NativeMath, PROX, TARGETS_PER_FRAME,
                   make_battle, spotting)


def make_entries(n_entities, rng):
    """Build the per-entity dicts exactly like contact_build does."""
    mocks, camo = make_battle(n_entities, rng)
    entries = []
    for i, m in enumerate(mocks):
        entries.append({
            'id': 1000 + i,
            'team': m.team,
            'position': (m.position[0], m.position[1], m.position[2]),
            'alive': bool(m.alive),
            '_spot_view_range': m.view_range,
            '_spot_camouflage': camo[i],
            'class_tag': 'mediumTank',
        })
    return mocks, camo, entries


def python_prefilter_dicts(living, targets_entries):
    """Literal shape of offline_battle.py:6382-6430 (engine parts removed)."""
    out = []
    for target in targets_entries:
        observing_team = 2 if target['team'] == 1 else 1
        target_camo = target.get('_spot_camouflage', 0.0)
        tp = target['position']
        observer_distances = []
        for observer in living:
            if observer['team'] != observing_team:
                continue
            op = observer['position']
            dx = tp[0] - op[0]
            dz = tp[2] - op[2]
            distance_sq = dx * dx + dz * dz
            if distance_sq > 250000.0:
                continue
            observer_distances.append((distance_sq, observer))
        observer_distances.sort(key=lambda item: item[0])
        picked = []
        for distance_sq, observer in observer_distances:
            if distance_sq <= PROX ** 2:
                picked.append((observer['id'], distance_sq, 1))
                continue
            bound = spotting.foliage_visibility_bound(
                distance_sq, observer.get('_spot_view_range'), target_camo,
                FOLIAGE_BONUS)
            if bound is False:
                continue
            picked.append((observer['id'], distance_sq,
                           1 if bound is True else 2))
        out.append(picked)
    return out


def main(frames=1000, n_entities=31):
    rng = random.Random(99)
    mocks, camo, entries = make_entries(n_entities, rng)
    living = [e for e in entries if e['alive']]
    native = NativeMath(n_entities)
    native.fill(mocks, camo)

    order = list(range(n_entities))
    cursor = 0
    frame_targets = []
    for _ in range(frames):
        rot = order[cursor:] + order[:cursor]
        cursor = (cursor + TARGETS_PER_FRAME) % n_entities
        frame_targets.append(rot[:TARGETS_PER_FRAME])

    # correctness against the dict-shaped reference
    bad = 0
    for targets in frame_targets[:50]:
        ref = python_prefilter_dicts(living, [entries[t] for t in targets])
        got = native.run(targets, 1)
        for slot in range(len(targets)):
            a = [(i, int(f)) for i, _d, f in ref[slot]]
            b = [(1000 + i, int(f)) for i, _d, f in got[slot]]  # got idx -> mod id
            if a != b:
                bad += 1
    print('dict-shaped correctness: %d mismatches / 50 frames' % bad)

    def t_py():
        t0 = time.perf_counter()
        for targets in frame_targets:
            python_prefilter_dicts(living, [entries[t] for t in targets])
        return (time.perf_counter() - t0) * 1000.0 / frames

    def t_c(threads):
        t0 = time.perf_counter()
        for targets in frame_targets:
            native.run(targets, threads)
        return (time.perf_counter() - t0) * 1000.0 / frames

    def t_fill():
        t0 = time.perf_counter()
        for _ in range(frames):
            native.fill(mocks, camo)
        return (time.perf_counter() - t0) * 1000.0 / frames

    py = t_py()
    fill = t_fill()
    c1 = t_c(1)
    print('entities=%d  frames=%d' % (n_entities, frames))
    print('  python (dicts, как в моде): %6.3f ms/frame' % py)
    print('  C 1 thread               : %6.3f ms/frame  (speedup %.1fx)'
          % (c1, py / c1 if c1 else 0))
    print('  SoA fill per frame       : %6.3f ms/frame' % fill)
    print('  NET gain (py - c - fill) : %6.3f ms/frame' % (py - c1 - fill))
    print('  in-game contact_targets  : 1.590 ms/frame (PERF, 30 bots)')
    print('  => prefilter is %.0f%% of contact_targets'
          % (100.0 * py / 1.59))
    return bad == 0


if __name__ == '__main__':
    ok = True
    for n in (31, 60):
        ok = main(n_entities=n) and ok
        print()
    sys.exit(0 if ok else 1)
