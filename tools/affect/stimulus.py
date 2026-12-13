#!/usr/bin/env python3
"""Stimulus classifier for SOP's affect state — a Muse adaptation of
StiraCore's stimulus_detector / stimulus_classifier (rule_only mode).

Design: ~/workspace/tools/affect/DESIGN.md (刺激分類 section)

Two paths, both returning an *explained* stimulus (category, intensity,
fixed rule label — never message text) or an abstention reason code:

  heuristic  Faithful port of Stira's detect_stimulus_explained.
             Priority: breaker > tool outcome > user-message signals.
             Weak text signals only; intensities are Stira's.
  policy     SOP's attribution-policy constants (DESIGN.md) for events
             the agent has semantically verified (task completed,
             terminal failure, safety incident, explicit gratitude,
             explicit scolding). Asserted via --event, never guessed
             from text alone (a regex cannot tell attribution).

Usage:
  stimulus.py classify [--user-message T] [--agent-response T]
                       [--tool-outcome success|error] [--breaker-level L]
                       [--event KIND]
  stimulus.py classify ... --apply --source "<verified event>"

Without --apply this is a dry run: it prints the classification and
changes nothing. With --apply it forwards the stimulus to affect.py
(the single writer of the state file) and prefixes the logged source
with the rule label. Abstentions change nothing and are not logged
unless --log-abstain is given.
"""

import argparse
import importlib.util
import json
import re
import subprocess
import sys

# --- categories: validated against affect.py's EMOTION_MATRIX (no drift) ---
_spec = importlib.util.spec_from_file_location("affect", __file__.rsplit("/", 1)[0] + "/affect.py")
_affect = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_affect)
_KEYS = set(_affect.EMOTION_MATRIX)

JOY, THREAT, ACHIEVEMENT, LOSS, UNCERTAINTY, CONNECTION = (
    "joy", "threat", "achievement", "loss", "uncertainty", "connection")
assert {JOY, THREAT, ACHIEVEMENT, LOSS, UNCERTAINTY, CONNECTION} <= _KEYS

MAX_INTENSITY = 0.8  # Stira detector cap (affect.py's own cap is 0.85)

NO_UPDATE_REASONS = (
    "no_stimulus", "classifier_error", "unknown_stimulus",
    "no_change", "turn_incomplete",
)

# --- Stira rule patterns (stimulus_detector.py, HEAD 7878e51) ---
_QUESTION = re.compile(r"\b(why|how|what if|wonder|curious|unsure|confused|not sure)\b", re.IGNORECASE)
_GRATITUDE = re.compile(r"\b(thank you|thanks|appreciate|great job|well done|awesome|amazing)\b", re.IGNORECASE)
_GREETING = re.compile(r"^\s*(hi|hey|hello|good morning|good evening|sup|yo)\b", re.IGNORECASE)
_ERROR = re.compile(r"\b(error|fail(ed|ure)?|exception|traceback|crash(ed)?|denied|timeout)\b", re.IGNORECASE)
_SUCCESS = re.compile(r"\b(success(fully)?|done|completed|passed|fixed|resolved|works)\b", re.IGNORECASE)
_JOY = re.compile(r"\b(happy|excited|glad|delighted|joy|fun|lol|haha)\b", re.IGNORECASE)
_LOSS = re.compile(r"\b(sad|sorry to hear|lost|miss(ed)?|regret|unfortunate(ly)?)\b", re.IGNORECASE)
_GRATITUDE_JA = re.compile(r"ありがと|有難う|有り難う|感謝|助かった|助かりました|助かります")
_QUESTION_JA = re.compile(r"(?:ですか|ますか|でしょうか)[。.\s]*$")

# --- Muse local adaptations (documented in DESIGN.md) ---
# サンクス / 助かる: this user's everyday gratitude forms, missing upstream.
_GRATITUDE_JA_LOCAL = re.compile(r"サンクス|助かる")
# 教えて / 知りたい / わからない: this user's plain question forms. Upstream's
# JA question rule only catches polite ですか/ますか endings.
_QUESTION_JA_LOCAL = re.compile(r"教えて|知りたい|わからない|分かってない|わからん")

# --- SOP policy events (DESIGN.md attribution policy; semantic, asserted) ---
POLICY_EVENTS = {
    "task_completed":    (ACHIEVEMENT, 0.70, "policy: task completed"),
    "terminal_failure":  (LOSS,        0.60, "policy: terminal failure"),
    "safety_incident":   (THREAT,      0.85, "policy: safety incident"),
    "gratitude":         (CONNECTION,  0.50, "policy: explicit gratitude"),
    "scolding":          (THREAT,      0.60, "policy: explicit scolding"),
}


def cap(x: float) -> float:
    return max(0.0, min(x, MAX_INTENSITY))


def _tool_signal(tool_outcome):
    if tool_outcome == "error":
        return (THREAT, cap(0.4), "tool error")
    if tool_outcome == "success":
        return (ACHIEVEMENT, cap(0.4), "tool success")
    return None


def _breaker_signal(level):
    if not level:
        return None
    level = str(level).upper()
    if "CRITICAL" in level:
        return (THREAT, cap(0.8), "breaker CRITICAL")
    if "WARNING" in level:
        return (THREAT, cap(0.6), "breaker WARNING")
    return None


def detect(user_message=None, agent_response=None, tool_outcome=None, breaker_level=None):
    """Return (category, intensity, rule) or (None, reason_code)."""
    signal = _breaker_signal(breaker_level) or _tool_signal(tool_outcome)
    if signal:
        return signal

    msg = user_message or ""
    resp = agent_response or ""
    combined = f"{msg}\n{resp}"

    if _GRATITUDE.search(msg) or _GRATITUDE_JA.search(msg):
        return (CONNECTION, cap(0.5), "gratitude keyword")
    if _GRATITUDE_JA_LOCAL.search(msg):
        return (CONNECTION, cap(0.5), "gratitude keyword (JA local)")
    if _JOY.search(combined):
        return (JOY, cap(0.4), "joy keyword")
    if _LOSS.search(combined):
        return (LOSS, cap(0.4), "loss keyword")
    if _GREETING.search(msg):
        return (CONNECTION, cap(0.2), "greeting")

    is_question = (
        "?" in msg or "？" in msg or bool(_QUESTION.search(msg))
        or bool(_QUESTION_JA.search(msg)) or bool(_QUESTION_JA_LOCAL.search(msg))
    )
    is_long = len(resp) > 800
    if is_question and is_long:
        return (UNCERTAINTY, cap(0.3), "question + long response")
    if is_question:
        return (UNCERTAINTY, cap(0.35), "question")
    if is_long:
        return (CONNECTION, cap(0.3), "long response")
    return (None, "no_stimulus")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("classify")
    c.add_argument("--user-message", default=None)
    c.add_argument("--agent-response", default=None)
    c.add_argument("--tool-outcome", choices=("success", "error"), default=None)
    c.add_argument("--breaker-level", default=None,
                   help="reserved for the circuit-breaker port; WARNING/CRITICAL")
    c.add_argument("--event", choices=sorted(POLICY_EVENTS), default=None,
                   help="policy path: a semantically verified event kind")
    c.add_argument("--apply", action="store_true")
    c.add_argument("--source", default=None,
                   help="verified event reference (required with --apply)")
    c.add_argument("--log-abstain", action="store_true")
    args = p.parse_args()

    if args.event:
        category, intensity, rule = POLICY_EVENTS[args.event]
        path = "policy"
    else:
        result = detect(args.user_message, args.agent_response,
                        args.tool_outcome, args.breaker_level)
        if result[0] is None:
            out = {"classified": False, "reason": result[1]}
            print(json.dumps(out, ensure_ascii=False))
            if args.log_abstain:
                _affect.log_event({"kind": "classify_abstain", "reason": result[1]})
            return 0
        category, intensity, rule = result
        path = "heuristic"

    out = {"classified": True, "path": path, "category": category,
           "intensity": intensity, "rule": rule}
    if not args.apply:
        out["applied"] = False
        print(json.dumps(out, ensure_ascii=False))
        return 0

    if not args.source or not args.source.strip():
        print("--apply requires --source (attribution policy)", file=sys.stderr)
        return 1
    source = f"classifier:{rule} | {args.source}"
    r = subprocess.run(
        [sys.executable, _affect.__file__, "stimulus", category,
         str(intensity), "--source", source],
        capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stderr.strip(), file=sys.stderr)
        return r.returncode
    out["applied"] = True
    out["affect"] = json.loads(r.stdout)
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
