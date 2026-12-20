#!/usr/bin/env python3
"""Real policy learning over verified code-repair tasks.

Two learners, both trained on labels produced by actually running pytest:

* :class:`PolicyGradientRanker` - REINFORCE with a moving-average baseline
  (the one-step specialization of PPO).  At every step it sees a real failing
  test output plus K candidate function bodies and chooses one.
* :class:`CQLRanker` - Conservative Q-Learning on logged behaviour data.
  Rewards are the real pass/fail outcomes of the logged actions.

Evaluation has two levels: offline accuracy against verified labels, and
:func:`evaluate_with_execution`, which applies the chosen candidate to a
sandbox and runs the real test suite.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
import torch.optim as optim
from torch.distributions import Categorical

from training.real_features import CodeFeaturizer
from training.real_tasks import MutationTask, execute_candidate, load_tasks

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------


class CandidateScorer(nn.Module):
    """Scores each candidate conditioned on the failing-test context."""

    def __init__(self, feature_dim: int, hidden_dim: int = 128):
        super().__init__()
        self.feature_dim = feature_dim
        self.hidden_dim = hidden_dim
        self.net = nn.Sequential(
            nn.Linear(feature_dim * 2, hidden_dim),
            nn.ReLU(),
            nn.Linear(hidden_dim, hidden_dim),
            nn.ReLU(),
            nn.Linear(hidden_dim, 1),
        )

    def forward(self, context: torch.Tensor, candidates: torch.Tensor) -> torch.Tensor:
        ctx = context.unsqueeze(0).expand(candidates.shape[0], -1)
        return self.net(torch.cat([ctx, candidates], dim=-1)).squeeze(-1)


# ---------------------------------------------------------------------------
# Online policy gradient (REINFORCE + baseline)
# ---------------------------------------------------------------------------


@dataclass
class PGConfig:
    epochs: int = 30
    lr: float = 1e-3
    hidden_dim: int = 128
    entropy_coef: float = 0.01
    baseline_momentum: float = 0.9
    seed: int = 42


def train_policy_gradient(
    repo_root: Path,
    featurizer: CodeFeaturizer,
    train_tasks: Sequence[MutationTask],
    config: Optional[PGConfig] = None,
) -> Tuple[CandidateScorer, List[Dict]]:
    config = config or PGConfig()
    torch.manual_seed(config.seed)
    model = CandidateScorer(featurizer.dim, config.hidden_dim)
    optimizer = optim.Adam(model.parameters(), lr=config.lr)
    baseline = 0.0
    history: List[Dict] = []

    for epoch in range(config.epochs):
        order = torch.randperm(len(train_tasks)).tolist()
        total_loss = 0.0
        correct = 0
        for index in order:
            task = train_tasks[index]
            context, candidates = featurizer.transform_task(repo_root, task)
            context_t = torch.from_numpy(context)
            candidates_t = torch.from_numpy(candidates)
            logits = model(context_t, candidates_t)
            dist = Categorical(logits=logits)
            action = dist.sample()
            reward = 1.0 if action.item() == task.gold_index else 0.0
            advantage = reward - baseline
            loss = -dist.log_prob(action) * advantage - config.entropy_coef * dist.entropy()
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
            baseline = (
                config.baseline_momentum * baseline
                + (1.0 - config.baseline_momentum) * reward
            )
            total_loss += float(loss.item())
            correct += int(action.item() == task.gold_index)
        history.append(
            {
                "epoch": epoch + 1,
                "loss": total_loss / len(train_tasks),
                "train_accuracy": correct / len(train_tasks),
                "baseline": baseline,
            }
        )
        logger.info(
            "epoch %d/%d loss=%.4f train_acc=%.3f baseline=%.3f",
            epoch + 1,
            config.epochs,
            history[-1]["loss"],
            history[-1]["train_accuracy"],
            baseline,
        )
    return model, history


# ---------------------------------------------------------------------------
# Offline CQL (contextual bandit)
# ---------------------------------------------------------------------------


@dataclass
class CQLConfig:
    epochs: int = 40
    lr: float = 1e-3
    hidden_dim: int = 128
    alpha: float = 1.0
    rollouts_per_task: int = 4
    seed: int = 42


def train_cql(
    repo_root: Path,
    featurizer: CodeFeaturizer,
    train_tasks: Sequence[MutationTask],
    config: Optional[CQLConfig] = None,
) -> Tuple[CandidateScorer, List[Dict]]:
    """Train a conservative Q-function on real logged outcomes."""
    config = config or CQLConfig()
    torch.manual_seed(config.seed)
    rng = random.Random(config.seed)
    model = CandidateScorer(featurizer.dim, config.hidden_dim)
    optimizer = optim.Adam(model.parameters(), lr=config.lr)

    # Log real transitions: behaviour policy picks uniformly, reward is real.
    logs: List[Tuple[np.ndarray, np.ndarray, int, float]] = []
    for task in train_tasks:
        context, candidates = featurizer.transform_task(repo_root, task)
        for _ in range(config.rollouts_per_task):
            action = rng.randrange(len(task.candidates))
            reward = 1.0 if action == task.gold_index else 0.0
            logs.append((context, candidates, action, reward))

    history: List[Dict] = []
    for epoch in range(config.epochs):
        rng.shuffle(logs)
        total_loss = 0.0
        correct = 0
        for context, candidates, action, reward in logs:
            context_t = torch.from_numpy(context)
            candidates_t = torch.from_numpy(candidates)
            q_values = model(context_t, candidates_t)
            q_action = q_values[action]
            reward_t = torch.tensor(reward, dtype=torch.float32)
            td_loss = F.mse_loss(q_action, reward_t)
            conservative = torch.logsumexp(q_values, dim=0) - q_action
            loss = td_loss + config.alpha * conservative
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
            total_loss += float(loss.item())
            correct += int(int(q_values.argmax().item()) == action and reward == 1.0)
        history.append(
            {
                "epoch": epoch + 1,
                "loss": total_loss / max(1, len(logs)),
                "logged_positive": sum(1 for *_, r in logs if r > 0.0),
            }
        )
        if (epoch + 1) % 10 == 0 or epoch == 0:
            logger.info(
                "CQL epoch %d/%d loss=%.4f logged_positives=%d",
                epoch + 1,
                config.epochs,
                history[-1]["loss"],
                history[-1]["logged_positive"],
            )
    return model, history


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------


@torch.no_grad()
def predict_choice(
    repo_root: Path,
    featurizer: CodeFeaturizer,
    model: CandidateScorer,
    task: MutationTask,
) -> int:
    """Index of the candidate the model prefers for ``task``."""
    model.eval()
    context, candidates = featurizer.transform_task(repo_root, task)
    logits = model(torch.from_numpy(context), torch.from_numpy(candidates))
    return int(logits.argmax().item())


@torch.no_grad()
def offline_accuracy(
    repo_root: Path,
    featurizer: CodeFeaturizer,
    model: CandidateScorer,
    tasks: Sequence[MutationTask],
) -> float:
    if not tasks:
        return 0.0
    correct = 0
    for task in tasks:
        correct += int(
            predict_choice(repo_root, featurizer, model, task) == task.gold_index
        )
    return correct / len(tasks)


def random_expected_pass_rate(tasks: Sequence[MutationTask]) -> float:
    """Exact expected accuracy of uniform random choice (one gold per task)."""
    if not tasks:
        return 0.0
    return float(np.mean([1.0 / len(t.candidates) for t in tasks]))


def binomial_tail(k: int, n: int, p: float) -> float:
    """P(X >= k) for X ~ Binomial(n, p) - how surprising ``k`` hits are."""
    if n <= 0:
        return 1.0
    k = max(0, min(k, n))
    return float(
        sum(math.comb(n, i) * p**i * (1.0 - p) ** (n - i) for i in range(k, n + 1))
    )


# ---------------------------------------------------------------------------
# K-fold cross-validation
# ---------------------------------------------------------------------------


@dataclass
class CVConfig:
    folds: int = 5
    pg_epochs: int = 30
    pg_lr: float = 1e-3
    hidden_dim: int = 128
    entropy_coef: float = 0.01
    feature_components: int = 128
    seed: int = 42


def cross_validate(
    repo_root: Path,
    tasks: Sequence[MutationTask],
    config: Optional[CVConfig] = None,
) -> Dict:
    """Train and evaluate on every task exactly once, across ``folds`` folds.

    A single 20-task test split cannot separate 0.48 from 0.38 (each task is
    worth 4-5 points).  Cross-validation fits the featurizer inside each fold,
    predicts every task out-of-fold, and reports per-fold spread plus a pooled
    accuracy over the whole corpus.
    """
    config = config or CVConfig()
    if len(tasks) < config.folds * 2:
        raise ValueError(
            f"need at least {config.folds * 2} tasks for {config.folds}-fold CV, "
            f"got {len(tasks)}"
        )

    rng = random.Random(config.seed)
    indices = list(range(len(tasks)))
    rng.shuffle(indices)
    fold_of = {idx: position % config.folds for position, idx in enumerate(indices)}

    choices: Dict[str, int] = {}
    folds: List[Dict] = []
    correct = 0

    for fold in range(config.folds):
        train = [tasks[i] for i in indices if fold_of[i] != fold]
        test = [tasks[i] for i in indices if fold_of[i] == fold]
        featurizer = CodeFeaturizer(
            n_components=config.feature_components, seed=config.seed + fold
        ).fit(repo_root, train)
        model, history = train_policy_gradient(
            repo_root,
            featurizer,
            train,
            PGConfig(
                epochs=config.pg_epochs,
                lr=config.pg_lr,
                hidden_dim=config.hidden_dim,
                entropy_coef=config.entropy_coef,
                seed=config.seed + fold,
            ),
        )
        fold_correct = 0
        for task in test:
            choice = predict_choice(repo_root, featurizer, model, task)
            choices[task.id] = choice
            fold_correct += int(choice == task.gold_index)
        correct += fold_correct
        folds.append(
            {
                "fold": fold + 1,
                "train_tasks": len(train),
                "test_tasks": len(test),
                "accuracy": fold_correct / len(test),
                "final_train_accuracy": history[-1]["train_accuracy"],
            }
        )
        logger.info(
            "CV fold %d/%d: test=%d accuracy=%.3f (train %.3f)",
            fold + 1,
            config.folds,
            len(test),
            folds[-1]["accuracy"],
            folds[-1]["final_train_accuracy"],
        )

    accuracies = [f["accuracy"] for f in folds]
    pooled = correct / len(tasks)
    random_expected = random_expected_pass_rate(tasks)
    return {
        "folds": folds,
        "fold_accuracies": accuracies,
        "mean_fold_accuracy": float(np.mean(accuracies)),
        "std_fold_accuracy": float(np.std(accuracies, ddof=1)),
        "pooled_accuracy": pooled,
        "pooled_correct": correct,
        "tasks": len(tasks),
        "random_expected": random_expected,
        "binomial_p_value": binomial_tail(correct, len(tasks), random_expected),
        "choices": choices,
    }


def execute_choices(
    repo_root: Path,
    tasks: Sequence[MutationTask],
    choices: Dict[str, int],
    max_tasks: Optional[int] = None,
    seed: int = 42,
) -> Dict:
    """Apply stored predictions to a sandbox and run the real test for each."""
    selected = [t for t in tasks if t.id in choices]
    if max_tasks and max_tasks < len(selected):
        # Sample instead of slicing: corpus order is build order, which groups
        # tasks by module and would bias the execution estimate.
        selected = random.Random(seed).sample(selected, max_tasks)
    passed = 0
    results: List[Dict] = []
    for task in selected:
        ok, output = execute_candidate(repo_root, task, choices[task.id])
        passed += int(ok)
        results.append(
            {
                "id": task.id,
                "module": task.module,
                "qualname": task.qualname,
                "choice": choices[task.id],
                "gold": task.gold_index,
                "candidates": len(task.candidates),
                "passed": ok,
                "output_tail": output[-300:] if not ok else "",
            }
        )
    return {
        "tasks": len(results),
        "passed": passed,
        "pass_rate": passed / len(results) if results else 0.0,
        "random_expected": random_expected_pass_rate(selected),
        "results": results,
    }


def evaluate_with_execution(
    repo_root: Path,
    featurizer: CodeFeaturizer,
    model: CandidateScorer,
    tasks: Sequence[MutationTask],
    max_tasks: Optional[int] = None,
) -> Dict:
    """Choose a candidate, apply it, and run the real test. No simulation."""
    selected = list(tasks[:max_tasks]) if max_tasks else list(tasks)
    model.eval()
    results: List[Dict] = []
    passed = 0
    for task in selected:
        with torch.no_grad():
            context, candidates = featurizer.transform_task(repo_root, task)
            logits = model(torch.from_numpy(context), torch.from_numpy(candidates))
            choice = int(logits.argmax().item())
        ok, output = execute_candidate(repo_root, task, choice)
        passed += int(ok)
        results.append(
            {
                "id": task.id,
                "module": task.module,
                "qualname": task.qualname,
                "choice": choice,
                "gold": task.gold_index,
                "candidates": len(task.candidates),
                "passed": ok,
                "output_tail": output[-400:] if not ok else "",
            }
        )
    return {
        "tasks": len(results),
        "passed": passed,
        "pass_rate": passed / len(results) if results else 0.0,
        "results": results,
    }


# ---------------------------------------------------------------------------
# Checkpoints
# ---------------------------------------------------------------------------


def save_checkpoint(
    path: Path,
    model: CandidateScorer,
    config: Dict,
    metrics: Dict,
    history: Optional[Sequence[Dict]] = None,
) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    torch.save(
        {
            "state_dict": model.state_dict(),
            "feature_dim": model.feature_dim,
            "hidden_dim": model.hidden_dim,
            "config": config,
            "metrics": metrics,
            "history": list(history or []),
        },
        path,
    )
    return path


def load_checkpoint(path: Path) -> Tuple[CandidateScorer, Dict]:
    payload = torch.load(path, map_location="cpu", weights_only=False)
    model = CandidateScorer(payload["feature_dim"], payload["hidden_dim"])
    model.load_state_dict(payload["state_dict"])
    return model, payload


# ---------------------------------------------------------------------------
# CLI: cross-validated evaluation over an existing corpus
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks", type=Path, required=True)
    parser.add_argument("--repo", type=Path, default=Path("."))
    parser.add_argument("--folds", type=int, default=5)
    parser.add_argument("--epochs", type=int, default=30)
    parser.add_argument(
        "--execute",
        type=int,
        default=0,
        help="execution-verify this many out-of-fold predictions with real pytest",
    )
    parser.add_argument(
        "--output", type=Path, default=Path("training/output/cv_results.json")
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    tasks = load_tasks(args.tasks)
    result = cross_validate(
        args.repo,
        tasks,
        CVConfig(folds=args.folds, pg_epochs=args.epochs),
    )
    if args.execute:
        result["execution"] = execute_choices(
            args.repo, tasks, result["choices"], max_tasks=args.execute
        )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, indent=2, default=str), encoding="utf-8"
    )
    headline = {k: v for k, v in result.items() if k not in ("choices", "execution")}
    print(json.dumps(headline, indent=2, default=str))
    if "execution" in result:
        print(
            json.dumps(
                {k: result["execution"][k] for k in ("tasks", "passed", "pass_rate")},
                indent=2,
            )
        )
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
