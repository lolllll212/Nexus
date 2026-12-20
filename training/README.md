# NEXUS Training Pipeline

Execution-grounded training for a code-repair **candidate ranker**. Every
label, reward and score in this pipeline comes from running the repository's
real pytest suite against a real mutated source file. There is no random-reward
environment, no simulated benchmark and no fabricated metric in the active
pipeline.

> Historical note: `generate_questions.py`, `ingest_2022.py`, `rl_trainer.py`
> and `rl_advanced.py` are the previous synthetic pipeline. They are kept for
> reference but are **not** used by `pipeline.py`, and their outputs are not
> reported as results.

## What the model actually does

Given a failing test output plus `K` candidate implementations of the same
function (one correct, the rest real mutants that fail that test), choose the
candidate that makes the test pass.

```
failing test output ─┐
module / qualname    ├─► TF-IDF + SVD ─► scorer ─► argmax candidate
K candidate bodies  ─┘                             └─► apply + run pytest
```

That is a genuine, small, verifiable task. It is **not** LLM fine-tuning:
no language model is trained or updated here (see [Limits](#limits)).

## Phases

| Phase | What runs | Real evidence produced |
|---|---|---|
| 1. Task corpus | `real_tasks.py` mutates a real function, runs its real test | 145 tasks where the gold passes and every mutant fails |
| 2. Features | TF-IDF + TruncatedSVD fitted on the **train split only** | 128-dim features, `training/models/featurizer.joblib` |
| 3. Policy gradient | REINFORCE with moving-average baseline (one-step PPO) | `training/models/pg_ranker.pt` |
| 4. CQL | Conservative Q-learning on real logged pass/fail outcomes | `training/models/cql_ranker.pt` |
| 5. Curriculum + AutoML | Difficulty-staged retraining, measured hyperparameter sweep | `training/models/automl_ranker.pt` |
| 6. Evaluation | Offline accuracy **and** applying the chosen candidate to a sandbox and running pytest | per-task pass/fail records |
| 7. Report | `final_report.json` containing only measured numbers | `training/output/final_report.json` |

## How tasks are built (the important part)

`training/real_tasks.py`:

1. `discover_targets` walks `src/nexus/**.py` with `ast`, keeping every
   function/method that has a covering test file under `tests/unit/`.
2. The **unmodified** test file must pass in an isolated copy of `src/` +
   `tests/` (baseline, real subprocess pytest). Failing or slow tests are
   dropped.
3. A text-level semantic mutation is applied to the function
   (`==`→`!=`, `and`→`or`, `not` removal, `+`→`-`, `min`→`max`, `0`→`1`, …).
4. The mutant must **fail** the same test (real subprocess pytest). Mutants that
   still pass are equivalent and discarded.
5. The task's candidates are the original body (gold) plus up to 3 verified
   failing mutants, shuffled.

A task only exists if both pytest runs agreed. Three filters keep the labels
honest:

- **Code only.** Mutations that land inside a string literal or a comment are
  skipped (`_literal_spans` / `_inside_literal`). Without this, 16 % of mutants
  failed merely because an error message changed.
- **Word boundaries.** `cannot` is not mutated into `can`, and `x1` is not
  mutated into `x0` (which would only produce a `NameError`, not a semantic
  change).
- **Seeded sampling.** The operator list is ordered, so a fixed order would
  bias the corpus toward whichever operators appear first. Each target samples
  up to 12 mutations with a seeded RNG instead.

## Corpus

| Metric | Value |
|---|---|
| Verified tasks | 145 |
| Source modules | 37 |
| Test files | 15 |
| Candidates per task | 2–4 (mean 2.89) |
| Mutants per task | mean 1.89 |
| Mean baseline test time | 2.12 s |
| Split (pipeline run) | 101 train / 21 val / 23 test |

Mutation operators that survived verification:

| Mutation | Tasks | Mutation | Tasks |
|---|---|---|---|
| `not` removal | 33 | `-`→`+` | 8 |
| `or`→`and` | 15 | `1`→`0` | 6 |
| `+`→`-` | 15 | `*`→`/` | 5 |
| `0`→`1` | 14 | `==`→`!=` | 5 |
| `in`→`not in` | 11 | `and`→`or` | 5 |
| `is None`→`is not None` | 9 | `max`→`min` | 4 |
| `True`→`False` | 8 | `>`, `!=`, `%`, `min` | 6 total |

The corpus is smaller than the 500 originally targeted because only mutants
that provably break a passing test are admitted. Of 1025 discovered targets,
510 had a passing baseline test (19 of 32 unit test files); of those, 145
produced at least one non-equivalent mutant within the mutation budget.
Padding to 500 would have required fabricated tasks, so the count was left at
the real number.

## Measured results

### Single split (what `pipeline.py` reports)

`python -m training.pipeline --eval-tasks 40`, 179.6 s total on CPU:

| Model | Val accuracy (21) | Test accuracy (23) | Random baseline |
|---|---|---|---|
| Policy gradient (REINFORCE) | 0.667 | 0.478 | 0.380 |
| CQL (offline) | 0.381 | 0.348 | 0.380 |
| AutoML winner | 0.619 | 0.391 | 0.380 |

Execution evaluation applies the chosen candidate to a fresh sandbox and runs
the real test:

| Model | Passed | Rate | Random expected |
|---|---|---|---|
| `pg` | 11 / 23 | 47.8 % | 38.0 % |

Phase timings: features 1.0 s, policy gradient 40.5 s, CQL 29.7 s,
curriculum + AutoML 73.5 s, evaluation (23 real pytest runs) 34.8 s.

### 5-fold cross-validation (the reliable number)

A 23-task test set cannot separate 48 % from 38 % — each task is worth 4.3
points. `training/real_rl.py --folds 5` fits the featurizer inside each fold
and predicts every task out-of-fold:

| Metric | Value |
|---|---|
| Pooled accuracy | **0.572** (83 / 145) |
| Mean per-fold accuracy | 0.572 ± 0.052 |
| Fold accuracies | 0.483, 0.586, 0.586, 0.621, 0.586 |
| Random expected | 0.378 |
| Binomial p (better than random) | 1.7 × 10⁻⁶ |
| Final train accuracy per fold | 0.70 – 0.84 |

The single-split 47.8 % sits at the bottom of the fold spread, so it was an
unlucky draw rather than a different conclusion.

Execution verification of 60 sampled out-of-fold predictions (real pytest, not
offline labels):

| Passed | Rate | Random expected |
|---|---|---|
| 34 / 60 | **56.7 %** | 37.5 % |

Offline and execution numbers agree (57.2 % vs 56.7 %), which is the expected
behaviour: the offline label *is* the execution outcome.

Curriculum and the AutoML sweep are reported in `final_report.json` as measured
numbers. The sweep's winning configuration did **not** beat the default on the
single split (0.391 vs 0.478 test accuracy), which is reported as-is rather
than tuned away.

## Reproduction

```bash
# Full 7-phase run on the verified corpus (~3 min)
python -m training.pipeline

# 5-fold cross-validation + 60 real pytest executions (~5 min)
python -m training.real_rl --tasks training/data/real_tasks/tasks_expanded.jsonl \
    --folds 5 --epochs 30 --execute 60 --output training/output/cv_results.json

# Rebuild the corpus from scratch (~7 min, 1025 targets, 10 workers)
python -m training.real_tasks --count 400 --workers 10 --max-targets 1025 \
    --output training/data/real_tasks/tasks_expanded.jsonl

# Rebuild and retrain in one go
python -m training.pipeline --rebuild
```

Artifacts:

```
training/
├── data/real_tasks/tasks_expanded.jsonl  # 145 verified tasks (gold + mutants)
├── models/
│   ├── featurizer.joblib                 # fitted TF-IDF + SVD
│   ├── pg_ranker.pt                      # REINFORCE ranker
│   ├── cql_ranker.pt                     # CQL ranker
│   └── automl_ranker.pt                  # best sweep config, retrained
├── output/
│   ├── final_report.json                 # single-split measured metrics
│   ├── cv_results.json                   # 5-fold CV + execution results
│   ├── pipeline_stats.json               # per-phase detail incl. history
│   └── split.json                        # task ids per split
└── logs/pipeline_YYYYMMDD_HHMMSS.log
```

Checkpoints store `state_dict`, feature dim, hidden dim, config, metrics and
training history, so results can be re-verified without retraining:

```python
from training.real_rl import load_checkpoint, offline_accuracy
from training.real_features import CodeFeaturizer

model, payload = load_checkpoint("training/models/pg_ranker.pt")
featurizer = CodeFeaturizer.load("training/models/featurizer.joblib")
print(payload["metrics"]["test_accuracy"])
```

## Limits

Stated plainly, because the numbers above are only meaningful in context:

- **No LLM is fine-tuned.** `transformers`, `peft`, `trl` and `datasets` are
  not installed and no model server is reachable in this environment, so the
  trained artifact is a ~200 KB candidate-ranking network over TF-IDF+SVD
  features, not a coding model.
- **Modest corpus.** 145 tasks from one repository. Cross-validation makes the
  estimate stable, but 15 test files is a narrow slice of behaviour and the
  featurizer has only seen this codebase's vocabulary. Cross-repository
  transfer is untested.
- **Overfitting is visible.** Train accuracy reaches 0.70–0.84 per fold while
  held-out accuracy stays near 0.57; the model memorises task-specific tokens
  rather than learning a general repair heuristic.
- **Mutation-based labels.** The "gold" answer is the function body that was
  already in the repo; the task tests recognition of the correct body against
  real failing mutants, not synthesis of a fix from scratch.
- **Baseline test selection.** Only test files that pass in the sandbox and
  finish within 8 s are used, so 13 of 32 unit test files (and all of
  `tests/eval/`) are excluded from the corpus.
- **CQL underperforms the on-policy ranker** (0.348 vs 0.478 test accuracy).
  With 101 training tasks the conservative penalty is starved of data. It is
  reported because it was run, not because it won.
- **The corpus is not frozen.** Baselines are computed against the working
  tree, so edits by other agents change which test files pass and therefore
  which tasks can be built. Re-running the builder on a different tree yields
  a different corpus.
- **An earlier 107-task corpus** (before code-only mutation filtering, 17 test
  tasks) scored 64.7 % on its single split. It is not the reported result: the
  expanded corpus is larger, its mutants are code-only, and it is measured by
  cross-validation rather than one split.

## Legacy modules

| File | Status |
|---|---|
| `pipeline.py` | Active — real 7-phase pipeline |
| `real_tasks.py` | Active — task construction + execution eval |
| `real_features.py` | Active — TF-IDF + SVD featurizer |
| `real_rl.py` | Active — PG / CQL rankers, 5-fold CV |
| `rl_trainer.py` | Legacy — synthetic `NexusEnv` RL, not used |
| `rl_advanced.py` | Legacy — TD3/DreamerV2/etc., not used |
| `generate_questions.py` | Legacy — template-generated questions, not used |
| `ingest_2022.py` | Legacy — synthetic ingestion, not used |
| `safety_ecosystem.py` | Standalone safety tooling, unrelated to training |
