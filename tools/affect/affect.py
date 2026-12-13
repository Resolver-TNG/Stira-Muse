#!/usr/bin/env python3
"""SOP affect state — a file-based adaptation of StiraCore's NeuralState.

Design: ~/workspace/tools/affect/DESIGN.md
State:  ~/memory/affect-state.json (atomic replace, flock-guarded)
Log:    ~/memory/affect-log.jsonl (append-only)

Commands:
  init                         create the state file at baselines (idempotent)
  show                         print the current state (decay applied lazily)
  tick                         apply time decay only (for the hourly cron)
  stimulus <cat> <intensity> --source "<verified event>"
                               apply one stimulus per the attribution policy
"""

import argparse
import fcntl
import json
import math
import os
import sys
from datetime import datetime, timezone

STATE_PATH = os.path.expanduser("~/memory/affect-state.json")
LOG_PATH = os.path.expanduser("~/memory/affect-log.jsonl")
LOCK_PATH = os.path.expanduser("~/memory/.affect-state.lock")

DIMS = ("trust", "curiosity", "vigilance", "attachment", "stability", "satisfaction")

# Constants borrowed from StiraCore neural_state.py (verified 2026-12-09).
EMOTION_MATRIX = {
    "joy":         (0.02, 0.03, -0.02, 0.02, 0.02, 0.05),
    "threat":      (-0.01, 0.00, 0.08, 0.01, -0.02, -0.03),
    "achievement": (0.01, 0.02, -0.03, 0.01, 0.03, 0.06),
    "loss":        (-0.01, -0.01, 0.03, 0.04, -0.03, -0.04),
    "uncertainty": (0.00, 0.04, 0.04, 0.00, -0.01, -0.01),
    "connection":  (0.03, 0.01, -0.05, 0.06, 0.02, 0.03),
}
DECAY_RATES = {  # per hour
    "trust": 0.001, "curiosity": 0.008, "vigilance": 0.015,
    "attachment": 0.002, "stability": 0.005, "satisfaction": 0.010,
}
BASELINES = {
    "trust": 0.5, "curiosity": 0.5, "vigilance": 0.1,
    "attachment": 0.5, "stability": 0.7, "satisfaction": 0.5,
}
DECAY_MIN_INTERVAL_SEC = 60
MAX_INTENSITY = 0.85


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_iso(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def fresh_state():
    return {
        "schema_version": 1,
        "values": dict(BASELINES),
        "last_decay_check": now_iso(),
        "last_stimulus_time": None,
        "bc_window": [],
        "bc_score": 1.0,
    }


def load_state():
    if not os.path.exists(STATE_PATH):
        return None
    with open(STATE_PATH, encoding="utf-8") as f:
        return json.load(f)


def save_state(state):
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, STATE_PATH)


def log_event(entry):
    entry = {"ts": now_iso(), **entry}
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def apply_decay(state):
    """Move values toward baselines: full speed from above, half from below,
    never crossing the baseline. Returns hours elapsed applied."""
    last = parse_iso(state["last_decay_check"])
    now = datetime.now(timezone.utc)
    elapsed_h = (now - last).total_seconds() / 3600.0
    if elapsed_h * 3600 < DECAY_MIN_INTERVAL_SEC:
        return 0.0
    for dim in DIMS:
        v = state["values"][dim]
        base = BASELINES[dim]
        move = DECAY_RATES[dim] * elapsed_h
        if v > base:
            v = max(base, v - move)
        elif v < base:
            v = min(base, v + move * 0.5)
        state["values"][dim] = round(v, 4)
    state["last_decay_check"] = now_iso()
    return elapsed_h


def update_bc(state):
    w = state["bc_window"]
    if len(w) >= 2:
        mean = sum(w) / len(w)
        var = sum((x - mean) ** 2 for x in w) / len(w)
        state["bc_score"] = round(max(0.0, min(1.0, 1.0 - math.sqrt(var) * 5)), 4)
    else:
        state["bc_score"] = 1.0


class Lock:
    def __enter__(self):
        self.f = open(LOCK_PATH, "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def cmd_init(_args):
    with Lock():
        if load_state() is not None:
            print("already initialized")
            return 0
        state = fresh_state()
        save_state(state)
        log_event({"kind": "init", "after": state["values"]})
        print(json.dumps(state, ensure_ascii=False, indent=2))
        return 0


def cmd_show(_args):
    with Lock():
        state = load_state()
        if state is None:
            print("not initialized", file=sys.stderr)
            return 1
        apply_decay(state)
        save_state(state)
        print(json.dumps(state, ensure_ascii=False, indent=2))
        return 0


def cmd_tick(_args):
    with Lock():
        state = load_state()
        if state is None:
            print("not initialized", file=sys.stderr)
            return 1
        before = dict(state["values"])
        hours = apply_decay(state)
        save_state(state)
        if hours > 0 and state["values"] != before:
            log_event({"kind": "tick", "elapsed_h": round(hours, 3),
                       "before": before, "after": state["values"]})
        print(f"tick ok (elapsed {hours:.2f}h)")
        return 0


def cmd_stimulus(args):
    if args.category not in EMOTION_MATRIX:
        print(f"unknown category: {args.category}", file=sys.stderr)
        return 1
    if not (0 < args.intensity <= MAX_INTENSITY):
        print(f"intensity must be in (0, {MAX_INTENSITY}]", file=sys.stderr)
        return 1
    if not args.source.strip():
        print("--source is required (attribution policy: verified events only)",
              file=sys.stderr)
        return 1
    with Lock():
        state = load_state()
        if state is None:
            print("not initialized", file=sys.stderr)
            return 1
        apply_decay(state)
        before = dict(state["values"])
        deltas = EMOTION_MATRIX[args.category]
        for dim, d in zip(DIMS, deltas):
            v = state["values"][dim] + d * args.intensity
            state["values"][dim] = round(max(0.0, min(1.0, v)), 4)
        state["last_stimulus_time"] = now_iso()
        state["bc_window"] = (state["bc_window"] + [state["values"]["stability"]])[-20:]
        update_bc(state)
        save_state(state)
        log_event({"kind": "stimulus", "category": args.category,
                   "intensity": args.intensity, "source": args.source,
                   "before": before, "after": state["values"],
                   "bc_score": state["bc_score"]})
        print(json.dumps({"category": args.category, "intensity": args.intensity,
                          "after": state["values"], "bc_score": state["bc_score"]},
                         ensure_ascii=False))
        return 0


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    sub.add_parser("show")
    sub.add_parser("tick")
    sp = sub.add_parser("stimulus")
    sp.add_argument("category", choices=sorted(EMOTION_MATRIX))
    sp.add_argument("intensity", type=float)
    sp.add_argument("--source", required=True)
    args = p.parse_args()
    return {"init": cmd_init, "show": cmd_show, "tick": cmd_tick,
            "stimulus": cmd_stimulus}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
