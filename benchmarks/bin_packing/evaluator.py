"""Evaluator for the bin-packing suite (skydiscover plain-Python evaluator).

evaluate(program_path) scores the program's `priority` function on the
train split and returns skydiscover metrics: `combined_score` (mean of the
4 family qualities, higher is better, 1.0 = every instance at the lower
bound), one quality per family, and the excess-bins % per family.

evaluate_heldout(program_path) does the same on the held-out split; the
search never sees it, it is for reporting only.

The program runs in a separate process with a timeout, so a crash or an
endless loop in generated code cannot take the search down.
"""

import importlib.util
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TIMEOUT_SECONDS = 120


def _failure(error: str, eval_time: float = 0.0) -> dict:
    print(f"Evaluation failed: {error}")
    return {"combined_score": 0.0, "validity": 0.0, "eval_time": eval_time, "error": error}


def _run(program_path: str, split: str) -> dict:
    start = time.time()
    try:
        proc = subprocess.run(
            [sys.executable, os.path.join(HERE, "evaluator.py"), "--worker", program_path, split],
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return _failure(f"timed out after {TIMEOUT_SECONDS}s", time.time() - start)
    eval_time = time.time() - start
    lines = proc.stdout.strip().splitlines()
    if proc.returncode != 0 or not lines:
        return _failure(proc.stderr.strip()[-2000:] or "worker produced no output", eval_time)
    metrics = json.loads(lines[-1])
    metrics |= {"validity": 1.0, "eval_time": eval_time}
    print(f"Evaluation ({split}): combined_score={metrics['combined_score']:.5f}")
    return metrics


def evaluate(program_path: str) -> dict:
    return _run(os.path.abspath(program_path), "train")


def evaluate_heldout(program_path: str) -> dict:
    return _run(os.path.abspath(program_path), "heldout")


def _worker(program_path: str, split: str) -> None:
    """Runs in the child process: load the program, score it, print JSON."""
    sys.path.insert(0, HERE)
    from instances import load_instances
    from packing import score_instances

    spec = importlib.util.spec_from_file_location("candidate_program", program_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    metrics = score_instances(module.priority, load_instances(split))
    print(json.dumps(metrics))


if __name__ == "__main__" and len(sys.argv) == 4 and sys.argv[1] == "--worker":
    _worker(sys.argv[2], sys.argv[3])
