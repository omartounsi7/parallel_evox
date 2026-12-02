"""Test 1: how well does a local model do in independent one-shot attempts?

Each attempt sends the same prompt as skydiscover's first iteration would
(system message from config.yaml + skydiscover's full-rewrite template with
the First Fit program), extracts the returned program and scores it with the
suite's evaluator. Attempts are independent: nothing is fed back.

Talks to Ollama's native /api/chat, so thinking can be switched on or off.

Usage:
  .venv/bin/python benchmarks/bin_packing/one_shot_test.py --attempts 10 --think both

Outputs go to benchmarks/bin_packing/one_shot_runs/<timestamp>/: each
attempt's program and raw response, results.jsonl, and summary.txt.
"""

import argparse
import json
import re
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
TEMPLATE = REPO / "skydiscover/optimize/context_builder/default/templates/full_rewrite_user_message.txt"
sys.path.insert(0, str(HERE))
import evaluator  # noqa: E402
from instances import FAMILIES  # noqa: E402


def build_messages() -> list[dict]:
    """Same content skydiscover would send for a full rewrite of the initial program."""
    system = yaml.safe_load((HERE / "config.yaml").read_text())["prompt"]["system_message"]
    program = (HERE / "initial_program.py").read_text()
    metrics = evaluator.evaluate(str(HERE / "initial_program.py"))
    metric_lines = "\n".join(
        f"  - {k}: {v:.4f}" for k, v in metrics.items() if k in FAMILIES or k == "combined_score"
    )
    user = TEMPLATE.read_text().format(
        metrics=metric_lines,
        improvement_areas="improve combined_score",
        previous_attempts="No previous attempts.",
        other_context_programs="",
        current_program=f"# Current Program\n```python\n{program}```",
        language="python",
        timeout_warning="",
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def ask_ollama(host: str, model: str, messages: list[dict], think: bool, temperature: float) -> dict:
    body = {
        "model": model,
        "messages": messages,
        "stream": False,
        "think": think,
        "options": {"temperature": temperature, "num_predict": 16384, "num_ctx": 32768},
    }
    request = urllib.request.Request(
        f"{host}/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=1800) as response:
        return json.loads(response.read())


def extract_program(text: str) -> str | None:
    """The last fenced code block that defines `priority`."""
    blocks = re.findall(r"```(?:python|py)?\s*\n(.*?)```", text, re.DOTALL)
    blocks = [b for b in blocks if "def priority" in b]
    return blocks[-1] if blocks else None


def run_attempt(args, messages, think: bool, index: int, out_dir: Path) -> dict:
    tag = f"think-{'on' if think else 'off'}_{index:02d}"
    start = time.time()
    try:
        reply = ask_ollama(args.host, args.model, messages, think, args.temperature)
    except Exception as e:  # network error, timeout, ...
        return {"attempt": tag, "think": think, "ok": False, "error": f"request failed: {e}"}
    seconds = time.time() - start
    content = reply["message"].get("content", "")
    thinking = reply["message"].get("thinking", "") or ""
    (out_dir / f"{tag}_response.md").write_text(
        f"# thinking\n\n{thinking}\n\n# content\n\n{content}"
    )
    row = {
        "attempt": tag,
        "think": think,
        "seconds": round(seconds, 1),
        "output_tokens": reply.get("eval_count"),
        "thinking_chars": len(thinking),
        "done_reason": reply.get("done_reason"),
    }
    program = extract_program(content)
    if program is None:
        return row | {"ok": False, "error": "no code block defining priority"}
    path = out_dir / f"{tag}.py"
    path.write_text(program)
    metrics = evaluator.evaluate(str(path))
    if metrics.get("validity") != 1.0:
        return row | {"ok": False, "error": metrics.get("error", "invalid")[-300:]}
    heldout = evaluator.evaluate_heldout(str(path))
    return row | {
        "ok": True,
        "combined_score": metrics["combined_score"],
        **{f: metrics[f] for f in FAMILIES},
        "heldout_combined": heldout.get("combined_score", 0.0),
    }


def summarize(rows: list[dict]) -> str:
    from baselines import best_fit, first_fit
    from instances import load_instances
    from packing import score_instances

    train = load_instances("train")
    refs = {"First Fit": score_instances(first_fit, train), "Best Fit": score_instances(best_fit, train)}
    cols = ["combined_score", *FAMILIES]
    lines = [f"{'attempt':<16}{'sec':>6}{'tokens':>8}" + "".join(f"{c[:9]:>11}" for c in cols) + f"{'heldout':>10}"]
    for name, m in refs.items():
        lines.append(f"{name:<16}{'':>14}" + "".join(f"{m[c]:>11.4f}" for c in cols))
    for r in rows:
        head = f"{r['attempt']:<16}{r.get('seconds', 0):>6.0f}{r.get('output_tokens') or 0:>8}"
        if r["ok"]:
            lines.append(head + "".join(f"{r[c]:>11.4f}" for c in cols) + f"{r['heldout_combined']:>10.4f}")
        else:
            lines.append(head + f"   FAILED: {r['error'][:90]!r}")
    for think in (False, True):
        group = [r for r in rows if r["think"] == think]
        valid = [r for r in group if r["ok"]]
        if not group:
            continue
        lines.append(f"\nthink={'on' if think else 'off'}: {len(valid)}/{len(group)} valid")
        if valid:
            scores = [r["combined_score"] for r in valid]
            secs = [r["seconds"] for r in group if "seconds" in r]
            lines.append(
                f"  combined: mean {sum(scores) / len(scores):.4f}, best {max(scores):.4f}; "
                f"beat Best Fit: {sum(s > refs['Best Fit']['combined_score'] for s in scores)}; "
                f"mean time {sum(secs) / len(secs):.0f}s"
            )
            lines.append("  best per family: " + ", ".join(f"{f} {max(r[f] for r in valid):.4f}" for f in FAMILIES))
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--attempts", type=int, default=10)
    parser.add_argument("--think", choices=["on", "off", "both"], default="both")
    parser.add_argument("--model", default="flint")
    parser.add_argument("--host", default="http://localhost:11434")
    parser.add_argument("--temperature", type=float, default=0.7)
    args = parser.parse_args()

    out_dir = HERE / "one_shot_runs" / datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir.mkdir(parents=True)
    messages = build_messages()
    (out_dir / "prompt.md").write_text("\n\n".join(f"# {m['role']}\n\n{m['content']}" for m in messages))

    modes = {"on": [True], "off": [False], "both": [False, True]}[args.think]
    rows = []
    for think in modes:
        for i in range(args.attempts):
            row = run_attempt(args, messages, think, i, out_dir)
            rows.append(row)
            print(json.dumps(row), flush=True)
            with open(out_dir / "results.jsonl", "a") as f:
                f.write(json.dumps(row) + "\n")
    summary = summarize(rows)
    (out_dir / "summary.txt").write_text(summary + "\n")
    print("\n" + summary)


if __name__ == "__main__":
    main()
