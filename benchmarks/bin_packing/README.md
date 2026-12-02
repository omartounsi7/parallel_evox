# Bin-packing suite

Evolve a `priority(item, bins)` function for **online** bin packing (FunSearch
style): items arrive one by one, and each goes to the candidate bin with the
highest score. Sizes are given as fractions of the capacity, and the last
candidate is always a fresh empty bin (choosing it opens a new bin).

Score per instance: `lower_bound / bins_used` (1.0 = perfect), with
`lower_bound = ceil(total size / capacity)`. `combined_score` is the mean over
4 families (5 instances each, fixed seeds):

| Family | Items | Notes |
|---|---|---|
| uniform | C=150, 500 sizes uniform in [20, 100] | OR-Library style |
| weibull | C=100, 1000 sizes ~ Weibull(shape 3, scale 45) | FunSearch's distribution |
| triplets | C=1000, 300 sizes in [250, 490] | Falkenauer style; optimum = 3 items per bin, quality 1.0 |
| staged | C=100, 500 small items in [10, 40] first, then 250 large in [50, 70] | Adversarial order; optimum = 1 large + 2 small per bin, quality 1.0 |

A separate held-out split (different seeds) is scored by `evaluate_heldout`
for reporting only; the search never sees it.

## Files

- `instances.py`: instance generators and the train / held-out splits
- `packing.py`: the online packing loop and the scoring
- `evaluator.py`: skydiscover evaluator (runs the program in a subprocess)
- `initial_program.py`: starting program (First Fit)
- `config.yaml`: skydiscover config (Flint through Ollama, EvoX)
- `baselines.py`: scores First Fit, Best Fit, Worst Fit and offline FFD
- `one_shot_test.py`: Test 1, independent one-shot attempts by a local model

## Reference scores (train)

| Rule | combined | uniform | weibull | triplets | staged |
|---|---|---|---|---|---|
| First Fit (start) | 0.8814 | 0.9460 | 0.9540 | 0.9043 | 0.7213 |
| Best Fit | 0.8837 | 0.9513 | 0.9581 | 0.9043 | 0.7213 |
| FFD (offline) | 0.9548 | 0.9873 | 0.9946 | 0.8562 | 0.9812 |

## Commands

```bash
.venv/bin/python benchmarks/bin_packing/baselines.py
.venv/bin/python benchmarks/bin_packing/one_shot_test.py --attempts 10 --think both
```
