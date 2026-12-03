# Parallel EvoX: plan

Status: **draft for review**. Nothing in it is built yet.

## Goal

Answer one question: **with everything else held fixed, does deploying K search strategies at once,
sharing one pool of solutions, beat EvoX's one strategy at a time?**

So the build has two constraints:

- **k = 1 is exactly skydiscover's EvoX.** Not a re-implementation of it: the same code path.
- **K > 1 changes only what parallelism requires.** Everything else (the solution prompt, the
  strategy prompt, the archive, the checks, the scoring formula, the budget) stays EvoX's, so that a
  difference between the arms can be put down to K.

The design borrows my-evox's portfolio (its D19 to D25, `scheduler.py`, `judge.py`, the slot logic in
`loop.py`) and adapts it to skydiscover. P1 to P12 below are the decisions; the steps that build them
follow.

## What we take from my-evox, and what we leave

| my-evox | Here | Why |
|---|---|---|
| K strategies in slots, one shared pool (D19) | **Taken** (P2, P3) | The idea itself |
| Warm-up, then round-robin (D20) | **Taken** (P4) | Simplest fair schedule |
| Discounted-UCB bandit with rank rewards (D20) | **Later, optional** (P4) | A second variable; round-robin first |
| Sequential start, slots filled one at a time (D21) | **Taken** (P5) | my-evox's Milestone 6: strategies deployed together were judged and replaced together |
| Judged on its own children: stagnation, credit (D23 to D25) | **Taken, with EvoX's threshold and formula** (P6, P7) | Needed to know which strategy to replace; EvoX's numbers keep it comparable with k = 1 |
| Starvation (D25) | **Only with the bandit** (P4) | Round-robin cannot starve a strategy |
| "Active strategies" block in the strategy prompt (D21, App. B) | **Taken** (P8) | New strategies should complement the running ones |
| Writing strategies in the background (D22), parallel workers (D9) | **Left out** (P11) | One local GPU: no wall-time gain, and the budget counts iterations |
| Directions, framework-owned solutions, Docker, repairs, rank-drawn parents, its own J, relative τ | **Left out** | Each changes EvoX for k = 1 too; they would confound the comparison |

## Decisions

### P1. k = 1 runs skydiscover's code, untouched
`search.num_strategies` (default 1) is a new config field. With 1, `route.py` builds the existing
`CoEvolutionController`, unchanged. With K > 1, it builds `ParallelCoEvolutionController`, a subclass
in a new file. The original EvoX files are not edited, except two additive changes that do nothing
when K = 1: the config field (P1) and an optional prompt block (P8).
*Why:* the cleanest guarantee that the k = 1 arm is skydiscover's EvoX. The only patch both arms share
is the parser fix already made (last code block).

### P2. The shared pool: a portfolio database
skydiscover's strategy *is* a database (`EvolvedProgramDatabase`, with `add` and `sample`). With K > 1
the controller's `self.database` is a `PortfolioDatabase`:

```
controller.database = PortfolioDatabase   (subclass of ProgramDatabase: the canonical pool)
    add(child)   -> stored in the pool, then add(child) on each of the K strategy databases
    sample()     -> the scheduler picks a slot; that strategy's sample() answers
    everything else (programs, best, save/load, statistics) -> the pool's own, inherited
```

- Every strategy sees every child, through its own `add`, as when EvoX migrates programs into a new
  strategy.
- The pool, not a strategy, is what the runner checkpoints, so a strategy that drops or alters
  programs cannot lose solutions.
- **Tagging:** `sample()` remembers which slot answered; the next child `add`ed is tagged with that
  strategy's id, and so is its parent's origin (`metadata["strategy_id"]`, `["parent_strategy_id"]`).
  Iterations run one at a time (P11), so this is unambiguous; the retries of one iteration share its
  parent and strategy.
*Why:* the runner and the base controller only know `self.database`; one object behind that name
keeps every other file unchanged.

### P3. K and the slots
K is fixed for a run (`num_strategies`, e.g. 3). Each slot holds one active strategy: its database,
its code, its judge (P6), and its fallback (P9).

### P4. Scheduling: round-robin, warm-ups not exclusive
- Strategies take turns, **round-robin** in slot order. A strategy replaced in place right after its
  turn leaves its slot's turn used; its replacement waits for the slot's next turn.
- A newly deployed strategy's first **W passes of its own** are its warm-up: it is not judged during
  them (P6), and no empty slot is filled while a strategy is in warm-up (P5). It is **not** served
  before the others.
- *As built (S4):* the draft had my-evox's exclusive warm-ups (strategies in warm-up served first).
  S4's first end-to-end run showed why not, with strategies written while the run waits: a strategy
  that stagnates during its warm-up is replaced at once by another in warm-up, and the other slots never
  get a turn again; the portfolio became EvoX with one strategy at a time. `RoundRobin(exclusive=True)`
  keeps my-evox's rule available; the controller does not use it.
- **Later, optional:** my-evox's discounted-UCB bandit (discount 0.9; reward = the child's rank among the
  working solutions, 0 if it failed), with starvation (no record in the run's last K·W iterations
  retires a strategy). Only if round-robin results suggest it is worth a second variable.

### P5. Sequential start
At iteration 0 only the initial strategy (random sampling) exists. It runs alone for its warm-up of W
iterations. Then one empty slot is filled: a strategy is written and deployed, and warms up; once its
warm-up is over, the next slot is filled; and so on until K are active. The initial strategy stays one
of the K and is judged like the others.
- *As built (S4, corrected in S7):* while a slot is empty, no strategy is replaced: the slots are
  filled first, each once no strategy is in warm-up. Once all K are filled, a stagnated strategy is
  replaced at once (without waiting for warm-ups), so that about one strategy is written per W
  iterations, as with K = 1. S4 let replacements happen during the start; in S7's run with Flint,
  where every strategy stagnated on schedule, a replacement then kept one strategy in warm-up at every
  pass and the third slot was never filled. With K = 3 and W = 10, the first newcomer warms up while
  taking turns with the initial strategy (about 20 iterations), the second with two others (about 30),
  so all three slots are full from about iteration 30, and the stagnated initial strategy is replaced
  then.
*Why:* K copies of the initial strategy would be identical, and K − 1 strategies written at once
would be written blind and alike.

### P6. Judging each strategy on its own children
For strategy s, each of its children i gets a gain g_i = s_i − b_i, with b_i the run's best score just
before the child was stored. A **record** is g_i > τ, with **τ = 0.01, EvoX's absolute threshold**.
- **Stagnation:** W of the strategy's own iterations in a row without a record, counted as EvoX counts
  them (once per pass of the loop, whatever the retries). W = `switch_interval`, 10 for 100 iterations.
- **Minimum trial:** a strategy is never judged before W iterations of its own (its warm-up).
- With K = 1 this is EvoX's test: every pass is the strategy's own.
*Why:* with a shared pool, the run's best score cannot say which strategy stalled. EvoX's τ and W keep
each strategy's trial as long as a k = 1 strategy's, so both arms write roughly the same number of
strategies (about 6 per 100 iterations in our baseline run).

### P7. Scoring a strategy
EvoX's formula, J = gain × w(b_start) / √W with w(b) = 1 + ln(1 + b), with **gain = the sum of the
positive gains g_i of the strategy's own children** (how much its children raised the run's best
score) instead of the run's gain during its window. With K = 1 the two are equal: the best score only
rises, and the sum of its rises is its net rise. The score goes to the archive entry when the strategy retires (and at the end of
the run for those still active), as EvoX does.

### P8. Writing a strategy
EvoX's machinery, unchanged: the inner `search_controller`, its archive (`SearchStrategyDatabase`), its
strategy prompt, its validation (`search_strategy_evaluator.py`), 3 attempts. One addition when K > 1:
an **"Active strategies" section** in the strategy prompt, listing the other active strategies (a
short description from their code's docstring or first comment, score so far, children and records) and asking for a strategy that complements them
rather than repeats them. The section is absent when K = 1, so the k = 1 prompt does not change.
- *As built (S5):* "## Other Active Search Algorithms", right after EvoX's search-window text. It says
  that K algorithms take turns over one shared population, that the new one is judged only on the
  iterations it chooses (about 1 in K), and lists each other active strategy: its slot, a description
  (its `EvolvedProgramDatabase` docstring, else its module docstring, else its first comment, cut to
  300 characters), its iterations, records and score so far. The controller passes them as
  `context["active_strategies"]`, which EvoX never sets.
- **The archive's first entry:** EvoX adds the initial strategy to the archive at its first switch. With
  K > 1 the first slot filling does the same (P5), and the initial strategy's entry gets its final score
  when it retires.

### P9. Failures
- **Writing fails** (all 3 attempts): with K = 1, EvoX keeps the current strategy. With K > 1, the same:
  a stagnated strategy keeps its slot and gets W more iterations before it is judged again; an empty
  slot (P5) stays empty for W iterations, then is tried again.
- **A deployed strategy's `sample` or `add` raises:** EvoX restores the previous strategy (its fallback)
  and repeats the iteration. With K > 1, the same per slot: that slot's previous strategy comes back,
  with the children stored meanwhile. For a slot first filled (no previous strategy), the slot is
  emptied.

### P10. Budget and fairness
- **Budget:** 100 iterations = 100 solution-LLM attempts, retries included, as EvoX counts them, in
  both arms.
- **Strategy-model calls** are outside the budget in both arms, as in EvoX; both arms log how many
  were made, so the comparison can say whether one arm used many more.
- **Same model, same config, same benchmark**, the parser patch in both.

### P11. Not built
Background writing of strategies, parallel workers, resuming a K > 1 run from a checkpoint (EvoX's own
resume already restarts the strategy level), multi-objective mode with K > 1, my-evox's directions.

### P12. What is logged, for the comparison
A `portfolio.jsonl` line per iteration: iteration, slot, strategy id, parent id and the strategy that
produced the parent, the child's score, the best score before and after, record or not, retries used;
and a line per strategy event (deployed, retired, failed write, fallback). With K = 1 the same file is
written from the existing controller's log by the analysis script (S6), so both arms are compared from
the same fields.
- *As built (S6):* `portfolio.jsonl` is written by Parallel EvoX only: a `pass` line per pass (iteration,
  attempts, strategy, slot, child, parent and the parent's strategy, child score, best before and after,
  record, error) and an `event` line for start, deployed, stagnated, replaced, write_failed, removed,
  restored, left_empty and end. Rather than reconstruct the file for K = 1, `scripts/compare_runs.py`
  reads both arms from what both write: the last checkpoint's programs (iteration, score, parent,
  strategy tags) and the `search/` folder (strategies written, failed writes). The strategy-level tables
  (credit, parents from other strategies) need the tags, so they exist for K > 1 only.

## Steps

Each step is one commit, about 300 lines or fewer including tests, with skydiscover's tests passing.
Work happens on a new branch, `parallel-strategies`, from `bin_packing_test_flint`.

**S0. Branch, config field, routing.** `search.num_strategies` (default 1) and `search.scheduler`
(`round_robin`). `route.py` picks `ParallelCoEvolutionController` (an empty subclass for now) when K > 1.
*Done when:* a test shows K = 1 builds `CoEvolutionController` and K = 3 the subclass; existing tests pass.

**S1. The portfolio database (P2, P3).** `evox/database/portfolio_database.py`: the pool, K slots,
`add` forwarded to every slot, `sample` delegated to the scheduled slot, children tagged.
*Done when:* unit tests with two hand-written strategies (two copies of the initial strategy, one
always picking the best) show every strategy holds every program, `sample` alternates, tags are right.

**S2. The scheduler (P4).** `evox/utils/scheduler.py`: warm-up first, then round-robin.
*Done when:* unit tests: warm-up order, round-robin order, a slot emptied and filled.

**S3. The judge (P6, P7).** `evox/utils/strategy_judge.py`: gains, records, stagnation over the
strategy's own iterations, J.
*Done when:* unit tests, including one showing that with a single strategy its stagnation test and J
match EvoX's on the same sequence of best scores.

**S4. The controller (P5, P8 without its prompt block, P9).** `evox/parallel_controller.py`: sequential
start, slot filling and replacement through the inner `search_controller`, archive entries, failures
and per-slot fallback.
*Done when:* an end-to-end test with a fake LLM (as `tests/test_smoke.py` does), K = 3, small W: slots
fill one at a time, a stagnated strategy is replaced, a failed write keeps the old one, the run ends
with every child in the pool.

**S5. The "Active strategies" prompt section (P8).**
*Done when:* a test shows the section in a K = 3 strategy prompt, and the K = 1 prompt identical to
before.

**S6. Logging and the analysis script (P12).** `portfolio.jsonl`; `scripts/compare_runs.py`: final
score mean ± 95% CI per arm, best-so-far vs iteration curves, held-out scores (the bin-packing
`evaluate_heldout`), per-strategy credit, how often a record was built on another strategy's parent,
strategy-model calls per arm.
*Done when:* it runs on `runs/evox_baseline_1` (k = 1) and on a fake K = 3 run.

**S7. Smoke run with Flint.** K = 3, `switch_interval` 3, 20 iterations on the bin-packing suite.
*Done when:* every slot filled, at least one replacement, the log readable; failure counts compared
with the k = 1 runs.

**S8. The experiment.** 3 runs of k = 1 (one exists) and 3 of K = 3, 100 iterations each; then S6's
comparison. **Blocked** until the benchmark can show a difference: with Flint, the k = 1 baseline
never beat Best Fit in 100 iterations, so both arms would likely tie at 0.8837.

## Open questions for review

1. **K = 3?** Larger K means fewer iterations per strategy (about 33 each over 100 iterations, the
   first 30 spent filling slots).
2. **W per strategy (P6):** W of a strategy's own iterations (recommended: same trial length as k = 1,
   about the same number of strategies written) or W/K (more strategies written in K > 1)?
3. **Warm-up exclusivity (P4):** settled in S4: not exclusive (see P4's "As built").
4. **The bandit:** build it after S8's first results, or not at all?
5. **The benchmark (S8):** a stronger generator model, an easier task, or another task, before the
   experiment runs.
