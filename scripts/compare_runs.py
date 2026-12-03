"""Compare runs of EvoX and Parallel EvoX (parallel_evox addition, plan S6).

Each arm is a name and some run folders (skydiscover's --output folders). Both arms are read
from the same fields: the programs of each run's last checkpoint (their iteration, score, parent
and, with Parallel EvoX, the strategy tags) and its search/ folder (the strategies written).
A Parallel EvoX run's portfolio.jsonl adds the strategies' names and the record threshold.

Writes, into --out:
  summary.md       final best score (mean, 95% CI, each run), held-out score of each run's best
                   program, the budget (programs, iterations lost to failures, strategies
                   written), and for runs with several strategies, each strategy's credit and
                   how often a child was built on another strategy's parent
  per_iteration.csv  arm, run, iteration, best score so far
  best_so_far.svg  the best score so far against iterations: each run, and each arm's mean

Usage (from the repository root):
  .venv/bin/python scripts/compare_runs.py \\
      --arm "EvoX (K=1)" runs/evox_baseline_1 runs/evox_baseline_2 \\
      --arm "Parallel EvoX (K=3)" runs/pevox_1 runs/pevox_2 \\
      --heldout benchmarks/bin_packing/evaluator.py --out runs/comparison
"""

from __future__ import annotations

import argparse
import csv
import glob
import importlib.util
import io
import json
import math
import os
import statistics
import tempfile
from contextlib import redirect_stdout
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape

# Two-sided 95% Student t quantiles, by degrees of freedom
T95 = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306,
       9: 2.262, 10: 2.228, 12: 2.179, 15: 2.131, 20: 2.086, 30: 2.042}  # fmt: skip
DEFAULT_THRESHOLD = 0.01  # EvoX's record threshold, when a run has no portfolio.jsonl


# ----------------------------------------------------------------------------
# Reading a run
# ----------------------------------------------------------------------------


def score_of(program: Dict[str, Any]) -> float:
    """A program's combined_score, 0 when missing, as the controllers read it."""
    score = (program.get("metrics") or {}).get("combined_score")
    return float(score) if isinstance(score, (int, float)) else 0.0


@dataclass
class Run:
    """What the comparison needs of one run folder."""

    path: str
    iterations: int
    programs: List[Dict[str, Any]]  # every program, in the order they were found
    writes: int  # strategies written (search/iteration_N folders)
    failed_writes: int
    passes: List[Dict[str, Any]] = field(default_factory=list)  # portfolio.jsonl
    events: List[Dict[str, Any]] = field(default_factory=list)
    heldout: Optional[float] = None

    @property
    def name(self) -> str:
        return os.path.basename(os.path.normpath(self.path))

    @property
    def children(self) -> List[Dict[str, Any]]:
        return [p for p in self.programs if p.get("iteration_found", 0) > 0]

    @property
    def best(self) -> Dict[str, Any]:
        """The best program; the earliest found among equals."""
        return max(self.programs, key=lambda p: (score_of(p), -p.get("iteration_found", 0)))

    @property
    def best_iteration(self) -> int:
        return int(self.best.get("iteration_found", 0))

    def curve(self) -> List[float]:
        """The best score so far after each iteration, 0 to iterations."""
        by_iteration: Dict[int, float] = {}
        for p in self.programs:
            it = int(p.get("iteration_found", 0))
            by_iteration[it] = max(by_iteration.get(it, -math.inf), score_of(p))
        best, curve = -math.inf, []
        for it in range(self.iterations + 1):
            best = max(best, by_iteration.get(it, -math.inf))
            curve.append(best)
        return curve

    @property
    def threshold(self) -> float:
        for event in self.events:
            if event.get("event") == "start" and "threshold" in event:
                return float(event["threshold"])
        return DEFAULT_THRESHOLD

    @property
    def num_strategies(self) -> int:
        for event in self.events:
            if event.get("event") == "start":
                return int(event.get("num_strategies", 1))
        return 1


def load_run(path: str) -> Run:
    """Read a run folder: its last checkpoint, its search/ folder, its portfolio.jsonl."""
    checkpoints = glob.glob(os.path.join(path, "checkpoints", "checkpoint_*"))
    if not checkpoints:
        raise FileNotFoundError(f"No checkpoint in {path}")
    last = max(checkpoints, key=lambda c: int(c.rsplit("_", 1)[1]))
    programs = []
    for program_file in glob.glob(os.path.join(last, "programs", "*.json")):
        with open(program_file) as f:
            programs.append(json.load(f))
    programs.sort(key=lambda p: (p.get("iteration_found", 0), p.get("timestamp", 0)))

    writes = failed = 0
    for metadata_file in glob.glob(os.path.join(path, "search", "iteration_*", "metadata.json")):
        writes += 1
        with open(metadata_file) as f:
            failed += bool(json.load(f).get("is_fallback"))

    passes: List[Dict[str, Any]] = []
    events: List[Dict[str, Any]] = []
    log = os.path.join(path, "portfolio.jsonl")
    if os.path.exists(log):
        with open(log) as f:
            for line in f:
                if line.strip():
                    record = json.loads(line)
                    (passes if record.get("type") == "pass" else events).append(record)
    return Run(path, int(last.rsplit("_", 1)[1]), programs, writes, failed, passes, events)


# ----------------------------------------------------------------------------
# Numbers
# ----------------------------------------------------------------------------


def mean_ci(values: List[float]) -> Tuple[float, Optional[float]]:
    """The mean and the half-width of its 95% confidence interval (Student t); no interval
    for a single value."""
    mean = statistics.fmean(values)
    if len(values) < 2:
        return mean, None
    df = len(values) - 1
    t = T95.get(df) or next((T95[d] for d in sorted(T95) if d >= df), 1.96)
    return mean, t * statistics.stdev(values) / math.sqrt(len(values))


def strategy_credit(run: Run) -> Optional[Dict[str, Any]]:
    """Each strategy's children, records and credited gain (the sum of its children's gains
    over the best of their moment), and how often a child was built on a parent produced by
    another strategy; None for a run without strategy tags (EvoX's own)."""
    children = run.children
    if not children or not all("strategy_id" in p.get("metadata", {}) for p in children):
        return None
    names = {e["strategy_id"]: "initial" for e in run.events if e.get("event") == "start"}
    for e in run.events:
        if e.get("event") in ("deployed", "replaced"):
            names[e["strategy_id"]] = str(e.get("strategy"))
    best = max((score_of(p) for p in run.programs if p.get("iteration_found", 0) == 0), default=0.0)
    table: Dict[str, Dict[str, Any]] = {}
    counts = {"children": 0, "other": 0, "own": 0, "seed": 0}
    record_counts = {"records": 0, "other": 0, "own": 0, "seed": 0}
    for child in children:
        sid = child["metadata"]["strategy_id"]
        parent_sid = child["metadata"].get("parent_strategy_id")
        gain = score_of(child) - best
        row = table.setdefault(
            sid, {"strategy": names.get(sid, sid[:8]), "children": 0, "records": 0, "gain": 0.0}
        )
        row["children"] += 1
        row["gain"] += max(gain, 0.0)
        source = "seed" if parent_sid is None else ("own" if parent_sid == sid else "other")
        counts["children"] += 1
        counts[source] += 1
        if gain > run.threshold:
            row["records"] += 1
            record_counts["records"] += 1
            record_counts[source] += 1
        best = max(best, score_of(child))
    return {"strategies": list(table.values()), "parents": counts, "records": record_counts}


def heldout_score(run: Run, evaluate: Callable[[str], Dict[str, Any]]) -> Optional[float]:
    """The held-out score of the run's best program."""
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
        f.write(run.best.get("solution", ""))
        path = f.name
    try:
        with redirect_stdout(io.StringIO()):
            metrics = evaluate(path)
        return score_of({"metrics": metrics})
    finally:
        os.unlink(path)


def load_heldout(evaluator_path: str) -> Callable[[str], Dict[str, Any]]:
    """An evaluator module's evaluate_heldout (its evaluate if it has none)."""
    spec = importlib.util.spec_from_file_location("heldout_evaluator", evaluator_path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return getattr(module, "evaluate_heldout", None) or module.evaluate


# ----------------------------------------------------------------------------
# The report
# ----------------------------------------------------------------------------


def fmt_ci(values: List[float]) -> str:
    mean, half = mean_ci(values)
    return f"{mean:.4f}" + (f" ± {half:.4f}" if half is not None else "")


def summary(arms: List[Tuple[str, List[Run]]]) -> str:
    lines = ["# Comparison of runs", ""]
    lines += ["## Final best score (train)", ""]
    lines += ["| Arm | Runs | Mean ± 95% CI | Each run (found at iteration) |", "|---|---|---|---|"]
    for name, runs in arms:
        each = ", ".join(f"{score_of(r.best):.4f} ({r.best_iteration})" for r in runs)
        lines.append(
            f"| {name} | {len(runs)} | {fmt_ci([score_of(r.best) for r in runs])} | {each} |"
        )
    if any(r.heldout is not None for _, runs in arms for r in runs):
        lines += ["", "## Held-out score of each run's best program", ""]
        lines += ["| Arm | Mean ± 95% CI | Each run |", "|---|---|---|"]
        for name, runs in arms:
            values = [r.heldout for r in runs if r.heldout is not None]
            each = ", ".join(f"{v:.4f}" for v in values)
            lines.append(f"| {name} | {fmt_ci(values) if values else '-'} | {each} |")
    lines += ["", "## Budget", ""]
    lines += [
        "| Arm | Run | Iterations | Programs produced | Iterations lost to failures "
        "| Strategies written | Writes failed |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, runs in arms:
        for r in runs:
            lost = r.iterations - len(r.children)
            lines.append(
                f"| {name} | {r.name} | {r.iterations} | {len(r.children)} | {lost} "
                f"| {r.writes} | {r.failed_writes} |"
            )
    credited = []
    for name, runs in arms:
        for r in runs:
            credit = strategy_credit(r)
            if credit is not None:
                credited.append((name, r, credit))
    if credited:
        lines += ["", "## Strategies (runs with several active at once)"]
        for name, r, c in credited:
            lines += ["", f"### {name}: {r.name}", ""]
            lines += ["| Strategy | Children | Records | Credited gain |", "|---|---|---|---|"]
            for row in sorted(c["strategies"], key=lambda row: -row["gain"]):
                lines.append(
                    f"| {row['strategy']} | {row['children']} | {row['records']} "
                    f"| {row['gain']:.4f} |"
                )
            p, rec = c["parents"], c["records"]
            lines += [
                "",
                f"Parents: of {p['children']} children, {p['other']} were built on a parent from "
                f"another strategy, {p['own']} on one of their own strategy, {p['seed']} on the "
                "initial program.",
                f"Records (gain > {r.threshold}): {rec['records']}; {rec['other']} built on another "
                f"strategy's parent, {rec['own']} on their own strategy's, {rec['seed']} on the "
                "initial program.",
            ]
    return "\n".join(lines) + "\n"


def write_csv(arms: List[Tuple[str, List[Run]]], path: str) -> None:
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["arm", "run", "iteration", "best_so_far"])
        for name, runs in arms:
            for r in runs:
                for it, value in enumerate(r.curve()):
                    if math.isfinite(value):
                        writer.writerow([name, r.name, it, f"{value:.6f}"])


# ----------------------------------------------------------------------------
# The chart: best score so far against iterations
# ----------------------------------------------------------------------------

# The reference palette's first two categorical slots (light, dark); the second arm is also
# dashed, so that identity never rests on colour alone.
SERIES = [("#257de0", "#338ced", ""), ("#f47230", "#e76624", "6 4")]
WIDTH, HEIGHT = 760, 460
LEFT, RIGHT, TOP, BOTTOM = 64, 190, 96, 52


def nice_ticks(low: float, high: float, count: int = 5) -> List[float]:
    """Round ticks from at or below low to at or above high."""
    if high <= low:
        high = low + 1e-6
    raw = (high - low) / count
    magnitude = 10 ** math.floor(math.log10(raw))
    step = next(m * magnitude for m in (1, 2, 2.5, 5, 10) if m * magnitude >= raw)
    value = math.floor(low / step) * step
    ticks = [round(value, 10)]
    while ticks[-1] < high:
        value += step
        ticks.append(round(value, 10))
    return ticks


def chart(arms: List[Tuple[str, List[Run]]], path: str) -> None:
    curves = [(i, r, r.curve()) for i, (_, runs) in enumerate(arms) for r in runs]
    values = [v for _, _, c in curves for v in c if math.isfinite(v)]
    ticks = nice_ticks(min(values), max(values))
    y_low, y_high = ticks[0], ticks[-1]
    x_high = max(r.iterations for _, r, _ in curves)
    plot_w, plot_h = WIDTH - LEFT - RIGHT, HEIGHT - TOP - BOTTOM

    def x(it: float) -> float:
        return LEFT + plot_w * it / max(x_high, 1)

    def y(v: float) -> float:
        return TOP + plot_h * (1 - (v - y_low) / ((y_high - y_low) or 1))

    def points(curve: List[float]) -> str:
        return " ".join(f"{x(i):.1f},{y(v):.1f}" for i, v in enumerate(curve) if math.isfinite(v))

    css = [
        ".viz-root{--surface:#ffffff;--text:#191919;--text2:#666666;--grid:#e5e5e5;"
        + "".join(f"--s{i}:{light};" for i, (light, _, _) in enumerate(SERIES))
        + "}",
        "@media (prefers-color-scheme: dark){.viz-root{--surface:#191919;--text:#efefef;"
        "--text2:#9c9c9c;--grid:#333333;"
        + "".join(f"--s{i}:{dark};" for i, (_, dark, _) in enumerate(SERIES))
        + "}}",
        "text{font-family:system-ui,sans-serif;fill:var(--text2);font-size:12px}",
        ".title{fill:var(--text);font-size:15px;font-weight:600}",
        ".label{fill:var(--text);font-size:12px}",
    ]
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" class="viz-root" width="{WIDTH}" '
        f'height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}" role="img" '
        'aria-label="Best score so far against iterations, each run and each arm\'s mean">',
        f"<style>{''.join(css)}</style>",
        f'<rect width="{WIDTH}" height="{HEIGHT}" style="fill:var(--surface)"/>',
        f'<text class="title" x="{LEFT}" y="28">Best score so far, by iteration</text>',
        f'<text x="{LEFT}" y="48">Thick line: the arm\'s mean over its runs; thin lines: each '
        "run. Hover a line for its numbers.</text>",
    ]
    # legend, one row under the subtitle
    lx = LEFT
    for i, (name, runs) in enumerate(arms):
        dash = SERIES[i % len(SERIES)][2]
        out.append(
            f'<line x1="{lx}" y1="70" x2="{lx + 24}" y2="70" stroke="var(--s{i % len(SERIES)})" '
            f'stroke-width="2" stroke-dasharray="{dash}"/>'
        )
        label = f"{name} ({len(runs)} run{'s' if len(runs) != 1 else ''})"
        out.append(f'<text class="label" x="{lx + 30}" y="74">{escape(label)}</text>')
        lx += 54 + 8 * len(label)
    # grid and axes
    for tick in ticks:
        out.append(
            f'<line x1="{LEFT}" y1="{y(tick):.1f}" x2="{LEFT + plot_w}" y2="{y(tick):.1f}" '
            'stroke="var(--grid)" stroke-width="1"/>'
        )
        out.append(
            f'<text x="{LEFT - 8}" y="{y(tick) + 4:.1f}" text-anchor="end">{tick:.4g}</text>'
        )
    for tick in nice_ticks(0, x_high):
        if tick <= x_high:
            out.append(
                f'<text x="{x(tick):.1f}" y="{TOP + plot_h + 20}" text-anchor="middle">'
                f"{tick:g}</text>"
            )
    out.append(
        f'<text x="{LEFT + plot_w / 2}" y="{HEIGHT - 12}" text-anchor="middle">Iteration</text>'
    )
    # each run, thin; each arm's mean, 2px, with a hover title and a direct label at its end
    for i, r, c in curves:
        out.append(
            f'<polyline points="{points(c)}" fill="none" stroke="var(--s{i % len(SERIES)})" '
            f'stroke-width="1.5" stroke-opacity="0.45" stroke-dasharray="{SERIES[i % len(SERIES)][2]}">'
            f"<title>{escape(r.name)}: final {c[-1]:.4f}, found at iteration {r.best_iteration}"
            "</title></polyline>"
        )
    ends: List[Tuple[float, int, str]] = []
    for i, (name, runs) in enumerate(arms):
        length = min(r.iterations for r in runs) + 1
        mean = [statistics.fmean(r.curve()[t] for r in runs) for t in range(length)]
        out.append(
            f'<polyline points="{points(mean)}" fill="none" stroke="var(--s{i % len(SERIES)})" '
            f'stroke-width="2" stroke-linejoin="round" stroke-dasharray="{SERIES[i % len(SERIES)][2]}">'
            f"<title>{escape(name)}: mean final {mean[-1]:.4f}</title></polyline>"
        )
        ends.append((y(mean[-1]), i, f"{name}: {mean[-1]:.4f}"))
    ends.sort()
    for k in range(1, len(ends)):  # keep direct labels at least 16px apart
        if ends[k][0] - ends[k - 1][0] < 16:
            ends[k] = (ends[k - 1][0] + 16, ends[k][1], ends[k][2])
    for label_y, i, text in ends:
        out.append(
            f'<text class="label" x="{LEFT + plot_w + 8}" y="{label_y + 4:.1f}">{escape(text)}</text>'
        )
    out.append("</svg>")
    with open(path, "w") as f:
        f.write("\n".join(out) + "\n")


# ----------------------------------------------------------------------------


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--arm", nargs="+", action="append", required=True, metavar=("NAME", "RUN"),
        help="an arm's name, then its run folders; give --arm once per arm",
    )  # fmt: skip
    parser.add_argument("--heldout", help="an evaluator.py with evaluate_heldout(path)")
    parser.add_argument("--out", required=True, help="the folder to write the report into")
    args = parser.parse_args(argv)

    evaluate = load_heldout(args.heldout) if args.heldout else None
    arms: List[Tuple[str, List[Run]]] = []
    for name, *paths in args.arm:
        if not paths:
            parser.error(f"--arm {name!r} has no run folder")
        runs = [load_run(path) for path in paths]
        if evaluate is not None:
            for r in runs:
                r.heldout = heldout_score(r, evaluate)
        arms.append((name, runs))

    os.makedirs(args.out, exist_ok=True)
    report = summary(arms)
    with open(os.path.join(args.out, "summary.md"), "w") as f:
        f.write(report)
    write_csv(arms, os.path.join(args.out, "per_iteration.csv"))
    chart(arms, os.path.join(args.out, "best_so_far.svg"))
    print(report)
    print(f"Written to {args.out}: summary.md, per_iteration.csv, best_so_far.svg")


if __name__ == "__main__":
    main()
