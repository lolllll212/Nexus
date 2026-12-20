#!/usr/bin/env python3
"""NEXUS real training pipeline.

Every phase is grounded in executable evidence from this repository:

1. Build verified code-repair tasks: mutate a real function, run its real test,
   keep only mutants that actually fail (``training/real_tasks.py``).
2. Fit real TF-IDF + SVD features on the training split
   (``training/real_features.py``).
3. Train a policy-gradient candidate ranker on verified labels.
4. Train a conservative Q-learner (CQL) on real logged outcomes.
5. Run a real curriculum experiment and a real hyperparameter search.
6. Evaluate on held-out tasks - both offline accuracy and *actual pytest
   execution* of the chosen candidate.
7. Write a report containing only measured numbers.

There is no random-reward environment, no simulated benchmark and no
fabricated score in this file.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import random
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from training.real_features import CodeFeaturizer
from training.real_rl import (
    CQLConfig,
    CandidateScorer,
    PGConfig,
    evaluate_with_execution,
    offline_accuracy,
    random_expected_pass_rate,
    save_checkpoint,
    train_cql,
    train_policy_gradient,
)
from training.real_tasks import (
    MutationTask,
    build_real_tasks,
    cleanup_thread_sandbox,
    load_tasks,
    save_tasks,
    summarize,
)

logger = logging.getLogger(__name__)


@dataclass
class PipelineConfig:
    """Configuration for the real pipeline."""

    # Task corpus
    num_tasks: int = 400
    tasks_output: str = "training/data/real_tasks/tasks_expanded.jsonl"
    reuse_tasks: bool = True
    repo_root: str = "."
    task_workers: int = 10
    seed: int = 42

    # Features
    feature_components: int = 128

    # Policy-gradient ranker
    pg_epochs: int = 30
    pg_lr: float = 1e-3
    pg_hidden: int = 128
    pg_entropy: float = 0.01

    # CQL ranker
    cql_epochs: int = 40
    cql_lr: float = 1e-3
    cql_hidden: int = 128
    cql_alpha: float = 1.0
    cql_rollouts: int = 4

    # Curriculum / AutoML
    use_curriculum: bool = True
    curriculum_stages: int = 3
    use_automl: bool = True
    automl_trials: int = 4
    automl_epochs: int = 6

    # Evaluation
    train_ratio: float = 0.70
    val_ratio: float = 0.15
    eval_execution_tasks: int = 20

    # Output
    output_dir: str = "training/output"
    checkpoint_dir: str = "training/models"
    log_dir: str = "training/logs"


class NexusTrainingPipeline:
    """Real, execution-grounded training pipeline."""

    def __init__(self, config: PipelineConfig):
        self.config = config
        self.repo_root = Path(config.repo_root).resolve()
        self.output_dir = Path(config.output_dir)
        self.checkpoint_dir = Path(config.checkpoint_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.checkpoint_dir.mkdir(parents=True, exist_ok=True)
        Path(config.log_dir).mkdir(parents=True, exist_ok=True)

        self.tasks: List[MutationTask] = []
        self.train: List[MutationTask] = []
        self.val: List[MutationTask] = []
        self.test: List[MutationTask] = []
        self.featurizer: Optional[CodeFeaturizer] = None
        self.models: Dict[str, CandidateScorer] = {}
        self.stats: Dict[str, Any] = {
            "start_time": datetime.now().isoformat(),
            "phases": {},
        }
        self._setup_logging()

    def _setup_logging(self) -> None:
        log_file = (
            Path(self.config.log_dir)
            / f"pipeline_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
        )
        handler = logging.FileHandler(log_file, encoding="utf-8")
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
        )
        root = logging.getLogger()
        root.setLevel(logging.INFO)
        root.addHandler(handler)
        console = logging.StreamHandler()
        console.setFormatter(logging.Formatter("%(levelname)s - %(message)s"))
        root.addHandler(console)
        logger.info("Pipeline logging initialized: %s", log_file)

    # ------------------------------------------------------------------
    # Phase 1: verified task corpus
    # ------------------------------------------------------------------

    async def phase1_build_tasks(self) -> Dict[str, Any]:
        logger.info("=" * 60)
        logger.info("PHASE 1: Building verified code-repair tasks")
        logger.info("=" * 60)
        started = time.perf_counter()
        output = Path(self.config.tasks_output)

        if self.config.reuse_tasks and output.exists():
            self.tasks = load_tasks(output)
            source = "reused"
            logger.info("Reusing %d verified tasks from %s", len(self.tasks), output)
        else:
            self.tasks = build_real_tasks(
                repo_root=self.repo_root,
                count=self.config.num_tasks,
                workers=self.config.task_workers,
                seed=self.config.seed,
            )
            save_tasks(self.tasks, output)
            source = "built"

        result = {
            "phase": "verified_task_corpus",
            "source": source,
            "duration_seconds": time.perf_counter() - started,
            "tasks_file": str(output),
            "summary": summarize(self.tasks),
        }
        self.stats["phases"]["phase1_tasks"] = result
        logger.info(
            "Phase 1 complete: %d tasks (%s)", len(self.tasks), source
        )
        return result

    # ------------------------------------------------------------------
    # Phase 2: real feature learning + split
    # ------------------------------------------------------------------

    async def phase2_features(self) -> Dict[str, Any]:
        logger.info("=" * 60)
        logger.info("PHASE 2: Fitting real code features")
        logger.info("=" * 60)
        started = time.perf_counter()

        tasks = list(self.tasks)
        rng = random.Random(self.config.seed)
        rng.shuffle(tasks)
        n_train = max(1, int(len(tasks) * self.config.train_ratio))
        n_val = max(1, int(len(tasks) * self.config.val_ratio))
        self.train = tasks[:n_train]
        self.val = tasks[n_train : n_train + n_val]
        self.test = tasks[n_train + n_val :]
        if not self.test:
            self.test = self.val

        self.featurizer = CodeFeaturizer(
            n_components=self.config.feature_components,
            seed=self.config.seed,
        ).fit(self.repo_root, self.train)
        featurizer_path = self.featurizer.save(
            self.checkpoint_dir / "featurizer.joblib"
        )

        split_path = self.output_dir / "split.json"
        split_path.write_text(
            json.dumps(
                {
                    "train": [t.id for t in self.train],
                    "val": [t.id for t in self.val],
                    "test": [t.id for t in self.test],
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        result = {
            "phase": "features",
            "duration_seconds": time.perf_counter() - started,
            "featurizer": str(featurizer_path),
            "feature_dim": self.featurizer.dim,
            "split": {
                "train": len(self.train),
                "val": len(self.val),
                "test": len(self.test),
            },
            "random_expected_test": random_expected_pass_rate(self.test),
        }
        self.stats["phases"]["phase2_features"] = result
        logger.info(
            "Phase 2 complete: dim=%d train=%d val=%d test=%d",
            self.featurizer.dim,
            len(self.train),
            len(self.val),
            len(self.test),
        )
        return result

    # ------------------------------------------------------------------
    # Phase 3: policy-gradient ranker
    # ------------------------------------------------------------------

    async def phase3_policy_gradient(self) -> Dict[str, Any]:
        logger.info("=" * 60)
        logger.info("PHASE 3: Policy-gradient candidate ranker")
        logger.info("=" * 60)
        started = time.perf_counter()
        assert self.featurizer is not None

        config = PGConfig(
            epochs=self.config.pg_epochs,
            lr=self.config.pg_lr,
            hidden_dim=self.config.pg_hidden,
            entropy_coef=self.config.pg_entropy,
            seed=self.config.seed,
        )
        model, history = train_policy_gradient(
            self.repo_root, self.featurizer, self.train, config
        )
        val_accuracy = offline_accuracy(
            self.repo_root, self.featurizer, model, self.val
        )
        test_accuracy = offline_accuracy(
            self.repo_root, self.featurizer, model, self.test
        )
        checkpoint = save_checkpoint(
            self.checkpoint_dir / "pg_ranker.pt",
            model,
            asdict(config),
            {"val_accuracy": val_accuracy, "test_accuracy": test_accuracy},
            history,
        )
        self.models["pg"] = model

        result = {
            "phase": "policy_gradient",
            "duration_seconds": time.perf_counter() - started,
            "checkpoint": str(checkpoint),
            "val_accuracy": val_accuracy,
            "test_accuracy": test_accuracy,
            "random_expected_test": random_expected_pass_rate(self.test),
            "history": history,
        }
        self.stats["phases"]["phase3_policy_gradient"] = result
        logger.info(
            "Phase 3 complete: val=%.3f test=%.3f (random %.3f)",
            val_accuracy,
            test_accuracy,
            result["random_expected_test"],
        )
        return result

    # ------------------------------------------------------------------
    # Phase 4: CQL offline ranker
    # ------------------------------------------------------------------

    async def phase4_cql(self) -> Dict[str, Any]:
        logger.info("=" * 60)
        logger.info("PHASE 4: CQL offline ranker")
        logger.info("=" * 60)
        started = time.perf_counter()
        assert self.featurizer is not None

        config = CQLConfig(
            epochs=self.config.cql_epochs,
            lr=self.config.cql_lr,
            hidden_dim=self.config.cql_hidden,
            alpha=self.config.cql_alpha,
            rollouts_per_task=self.config.cql_rollouts,
            seed=self.config.seed,
        )
        model, history = train_cql(
            self.repo_root, self.featurizer, self.train, config
        )
        val_accuracy = offline_accuracy(
            self.repo_root, self.featurizer, model, self.val
        )
        test_accuracy = offline_accuracy(
            self.repo_root, self.featurizer, model, self.test
        )
        checkpoint = save_checkpoint(
            self.checkpoint_dir / "cql_ranker.pt",
            model,
            asdict(config),
            {"val_accuracy": val_accuracy, "test_accuracy": test_accuracy},
            history,
        )
        self.models["cql"] = model

        result = {
            "phase": "cql_offline",
            "duration_seconds": time.perf_counter() - started,
            "checkpoint": str(checkpoint),
            "val_accuracy": val_accuracy,
            "test_accuracy": test_accuracy,
            "random_expected_test": random_expected_pass_rate(self.test),
            "history": history,
        }
        self.stats["phases"]["phase4_cql"] = result
        logger.info(
            "Phase 4 complete: val=%.3f test=%.3f", val_accuracy, test_accuracy
        )
        return result

    # ------------------------------------------------------------------
    # Phase 5: curriculum + AutoML (both measured)
    # ------------------------------------------------------------------

    async def phase5_curriculum_automl(self) -> Dict[str, Any]:
        logger.info("=" * 60)
        logger.info("PHASE 5: Curriculum + AutoML")
        logger.info("=" * 60)
        started = time.perf_counter()
        assert self.featurizer is not None
        results: Dict[str, Any] = {}

        if self.config.use_curriculum:
            ordered = sorted(self.train, key=lambda t: (t.difficulty, len(t.candidates)))
            stages = max(2, self.config.curriculum_stages)
            stage_size = max(1, len(ordered) // stages)
            stage_results: List[Dict[str, Any]] = []
            for stage in range(1, stages + 1):
                subset = ordered[: stage_size * stage] if stage < stages else ordered
                config = PGConfig(
                    epochs=max(3, self.config.pg_epochs // stages),
                    lr=self.config.pg_lr,
                    hidden_dim=self.config.pg_hidden,
                    entropy_coef=self.config.pg_entropy,
                    seed=self.config.seed + stage,
                )
                model, _ = train_policy_gradient(
                    self.repo_root, self.featurizer, subset, config
                )
                accuracy = offline_accuracy(
                    self.repo_root, self.featurizer, model, self.val
                )
                stage_results.append(
                    {
                        "stage": stage,
                        "train_tasks": len(subset),
                        "max_difficulty": max(t.difficulty for t in subset),
                        "val_accuracy": accuracy,
                    }
                )
                logger.info(
                    "Curriculum stage %d/%d: %d tasks, val=%.3f",
                    stage,
                    stages,
                    len(subset),
                    accuracy,
                )
            results["curriculum"] = stage_results

        if self.config.use_automl:
            trials: List[Dict[str, Any]] = []
            best: Optional[Tuple[float, PGConfig]] = None
            subset = self.train[: max(1, int(len(self.train) * 0.6))]
            lrs = [self.config.pg_lr, self.config.pg_lr / 3.0]
            hidden_dims = [max(32, self.config.pg_hidden // 2), self.config.pg_hidden]
            trial_index = 0
            for lr in lrs:
                for hidden in hidden_dims:
                    if trial_index >= self.config.automl_trials:
                        break
                    config = PGConfig(
                        epochs=self.config.automl_epochs,
                        lr=lr,
                        hidden_dim=hidden,
                        entropy_coef=self.config.pg_entropy,
                        seed=self.config.seed + trial_index,
                    )
                    model, _ = train_policy_gradient(
                        self.repo_root, self.featurizer, subset, config
                    )
                    accuracy = offline_accuracy(
                        self.repo_root, self.featurizer, model, self.val
                    )
                    trials.append(
                        {
                            "trial": trial_index + 1,
                            "lr": lr,
                            "hidden_dim": hidden,
                            "epochs": self.config.automl_epochs,
                            "val_accuracy": accuracy,
                        }
                    )
                    logger.info(
                        "AutoML trial %d: lr=%.1e hidden=%d val=%.3f",
                        trial_index + 1,
                        lr,
                        hidden,
                        accuracy,
                    )
                    if best is None or accuracy > best[0]:
                        best = (accuracy, config)
                    trial_index += 1
                if trial_index >= self.config.automl_trials:
                    break

            if best is not None:
                # Retrain the winning configuration on the full training split.
                final_config = PGConfig(
                    epochs=self.config.pg_epochs,
                    lr=best[1].lr,
                    hidden_dim=best[1].hidden_dim,
                    entropy_coef=self.config.pg_entropy,
                    seed=self.config.seed,
                )
                model, history = train_policy_gradient(
                    self.repo_root, self.featurizer, self.train, final_config
                )
                val_accuracy = offline_accuracy(
                    self.repo_root, self.featurizer, model, self.val
                )
                test_accuracy = offline_accuracy(
                    self.repo_root, self.featurizer, model, self.test
                )
                checkpoint = save_checkpoint(
                    self.checkpoint_dir / "automl_ranker.pt",
                    model,
                    asdict(final_config),
                    {"val_accuracy": val_accuracy, "test_accuracy": test_accuracy},
                    history,
                )
                self.models["automl"] = model
                results["automl"] = {
                    "trials": trials,
                    "best": {
                        "lr": best[1].lr,
                        "hidden_dim": best[1].hidden_dim,
                        "trial_val_accuracy": best[0],
                    },
                    "final": {
                        "checkpoint": str(checkpoint),
                        "val_accuracy": val_accuracy,
                        "test_accuracy": test_accuracy,
                    },
                }

        result = {
            "phase": "curriculum_automl",
            "duration_seconds": time.perf_counter() - started,
            "results": results,
        }
        self.stats["phases"]["phase5_curriculum_automl"] = result
        logger.info("Phase 5 complete")
        return result

    # ------------------------------------------------------------------
    # Phase 6: real evaluation (offline + actual pytest execution)
    # ------------------------------------------------------------------

    async def phase6_evaluation(self) -> Dict[str, Any]:
        logger.info("=" * 60)
        logger.info("PHASE 6: Evaluation (offline + real execution)")
        logger.info("=" * 60)
        started = time.perf_counter()
        assert self.featurizer is not None

        offline: Dict[str, Any] = {}
        for name, model in self.models.items():
            offline[name] = {
                "val_accuracy": offline_accuracy(
                    self.repo_root, self.featurizer, model, self.val
                ),
                "test_accuracy": offline_accuracy(
                    self.repo_root, self.featurizer, model, self.test
                ),
            }
        offline["random_expected_test"] = random_expected_pass_rate(self.test)

        # Pick the model on validation accuracy only. Selecting on the test
        # split would leak the held-out labels into the reported number.
        best_name = max(
            (name for name in self.models),
            key=lambda n: offline[n]["val_accuracy"],
        )
        subset = self.test[: self.config.eval_execution_tasks]
        execution = evaluate_with_execution(
            self.repo_root,
            self.featurizer,
            self.models[best_name],
            subset,
        )
        execution["model"] = best_name
        execution["random_expected"] = random_expected_pass_rate(subset)

        result = {
            "phase": "evaluation",
            "duration_seconds": time.perf_counter() - started,
            "offline": offline,
            "execution": execution,
            "best_model": best_name,
        }
        self.stats["phases"]["phase6_evaluation"] = result
        logger.info(
            "Phase 6 complete: offline test=%s; execution %s %d/%d (%.1f%%), random %.1f%%",
            {k: round(v["test_accuracy"], 3) for k, v in offline.items() if isinstance(v, dict)},
            best_name,
            execution["passed"],
            execution["tasks"],
            100 * execution["pass_rate"],
            100 * execution["random_expected"],
        )
        return result

    # ------------------------------------------------------------------
    # Phase 7: report
    # ------------------------------------------------------------------

    def phase7_finalize(self) -> Dict[str, Any]:
        logger.info("=" * 60)
        logger.info("PHASE 7: Final report")
        logger.info("=" * 60)
        started = time.perf_counter()
        self.stats["end_time"] = datetime.now().isoformat()

        evaluation = self.stats["phases"].get("phase6_evaluation", {})
        execution = evaluation.get("execution", {})
        summary = {
            "tasks_built": len(self.tasks),
            "train_tasks": len(self.train),
            "val_tasks": len(self.val),
            "test_tasks": len(self.test),
            "feature_dim": self.featurizer.dim if self.featurizer else 0,
            "offline_test_accuracy": {
                name: metrics["test_accuracy"]
                for name, metrics in evaluation.get("offline", {}).items()
                if isinstance(metrics, dict)
            },
            "random_expected_test": evaluation.get("offline", {}).get(
                "random_expected_test", 0.0
            ),
            "execution_model": execution.get("model"),
            "execution_pass_rate": execution.get("pass_rate", 0.0),
            "execution_tasks": execution.get("tasks", 0),
            "execution_passed": execution.get("passed", 0),
            "execution_random_expected": execution.get("random_expected", 0.0),
        }

        report = {
            "pipeline_config": asdict(self.config),
            "statistics": self.stats,
            "summary": summary,
        }
        report_path = self.output_dir / "final_report.json"
        stats_path = self.output_dir / "pipeline_stats.json"
        report_path.write_text(
            json.dumps(report, indent=2, default=str), encoding="utf-8"
        )
        stats_path.write_text(
            json.dumps(self.stats, indent=2, default=str), encoding="utf-8"
        )

        result = {
            "phase": "finalization",
            "duration_seconds": time.perf_counter() - started,
            "report_path": str(report_path),
            "stats_path": str(stats_path),
            "summary": summary,
        }
        self.stats["phases"]["phase7_finalization"] = result
        logger.info("Phase 7 complete: %s", report_path)
        return result

    # ------------------------------------------------------------------
    # Orchestration
    # ------------------------------------------------------------------

    async def run(self) -> Dict[str, Any]:
        logger.info("=" * 60)
        logger.info("STARTING NEXUS REAL TRAINING PIPELINE")
        logger.info("=" * 60)
        logger.info("Config: %s", asdict(self.config))
        started = datetime.now()
        try:
            await self.phase1_build_tasks()
            await self.phase2_features()
            await self.phase3_policy_gradient()
            await self.phase4_cql()
            await self.phase5_curriculum_automl()
            await self.phase6_evaluation()
            final = self.phase7_finalize()
            total = (datetime.now() - started).total_seconds()
            logger.info("PIPELINE COMPLETE in %.1fs", total)
            return {
                "status": "success",
                "total_duration_seconds": total,
                "summary": final["summary"],
                "phases": self.stats["phases"],
            }
        except Exception:
            logger.exception("Pipeline failed")
            self.stats["status"] = "failed"
            raise
        finally:
            cleanup_thread_sandbox()


async def main_async(config: PipelineConfig) -> Dict[str, Any]:
    pipeline = NexusTrainingPipeline(config)
    return await pipeline.run()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=400)
    parser.add_argument("--rebuild", action="store_true", help="rebuild the task corpus")
    parser.add_argument("--quick", action="store_true", help="short smoke run")
    parser.add_argument("--eval-tasks", type=int, default=40)
    args = parser.parse_args()

    config = PipelineConfig(
        num_tasks=args.count,
        reuse_tasks=not args.rebuild,
        eval_execution_tasks=args.eval_tasks,
    )
    if args.quick:
        config.pg_epochs = 6
        config.cql_epochs = 8
        config.automl_epochs = 2
        config.automl_trials = 2
        config.curriculum_stages = 2
        config.eval_execution_tasks = min(3, args.eval_tasks)
        config.num_tasks = min(config.num_tasks, 40)

    result = asyncio.run(main_async(config))
    print(json.dumps(result["summary"], indent=2, default=str))


if __name__ == "__main__":
    main()
