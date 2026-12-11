# Copyright (c) 2026, The Isaac Lab Arena Project Developers (https://github.com/isaac-sim/IsaacLab-Arena/blob/main/CONTRIBUTORS.md).
# All rights reserved.
#
# SPDX-License-Identifier: Apache-2.0

"""Export native Lab MDP2 episode records without an Arena task or progress tracker."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from isaaclab_arena.evaluation.episode_results_files import parse_episode_results_filename


class MDP2EpisodeRecorder:
    """Append completed native MDP2 episodes to Arena's JSONL record format.

    Attach after environment construction and call ``flush_new`` outside graph capture. One instance owns one
    environment reset/budget and rebuild; create a new instance for another budget rather than resetting it.
    """

    def __init__(self, env, path: str | Path, run_name: str, rebuild_index: int = 0):
        self.env = env.unwrapped
        assert self.env.cfg.episode_budget is not None, "MDP2 episode recording requires an episode budget"
        self.path = Path(path)
        parsed = parse_episode_results_filename(self.path.name)
        assert (
            parsed is not None and parsed.rebuild_index == rebuild_index
        ), "Use an Arena episode-results filename whose rebuild index matches this recorder"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        assert (
            not self.path.exists() or self.path.stat().st_size == 0
        ), f"Refusing to append a new budget to {self.path}"
        self.run_name = run_name
        self.rebuild_index = rebuild_index
        self.exported = 0
        # Use the compiled task schema, not progress-name heuristics: score/counts are not completion steps.
        self.completion_keys = {
            f"progress/{task_path or 'task'}": task_path or "task"
            for tree in self.env.mdp.tasks
            for task_path in tree.completes
        }

    def flush_new(self) -> int:
        """Append only newly completed rows, returning how many were written."""
        columns = self.env.episode_records()
        count = len(columns["world"])
        assert count >= self.exported, "The environment's episode budget was restarted; create a new recorder"
        if count == self.exported:
            return 0
        batch = {}
        for name, values in columns.items():
            values = values[self.exported : count]
            if hasattr(values, "detach"):
                values = values.detach().cpu().tolist()
            batch[name] = values
        records = [
            self._episode({name: values[i] for name, values in batch.items()}) for i in range(count - self.exported)
        ]
        with self.path.open("a", encoding="utf-8") as stream:
            for record in records:
                stream.write(json.dumps(record, allow_nan=False) + "\n")
        written = count - self.exported
        self.exported = count
        return written

    def _episode(self, native: dict[str, Any]) -> dict[str, Any]:
        criteria = {}
        events = []
        for key, name in self.completion_keys.items():
            step = int(native[key])
            complete = step >= 0
            criteria[name] = {
                "completed_sequences": int(complete),
                "total_sequences": 1,
                "score": float(complete),
                "is_complete": complete,
                "active_predicates": {"completion": None if complete else "completed"},
                "completion_step": step,
            }
            if complete:
                events.append({
                    "criteria_name": name,
                    "sequence_name": "completion",
                    "predicate_index": 0,
                    "predicate_name": "completed",
                    "step": step,
                })
        events.sort(key=lambda event: event["step"])
        success = native.get("termination/success")
        root_step = native.get("progress/task")
        score = native.get("progress/score")
        # Keep the native objective score: tracked observations need not be required for success.
        progress = {"criteria_by_name": criteria, "events": events}
        if score is not None and math.isfinite(score):
            progress["overall_score"] = float(score)
        if root_step is not None:
            progress["all_complete"] = root_step >= 0
        clean_native = {
            key: value if not isinstance(value, float) or math.isfinite(value) else None
            for key, value in native.items()
        }
        return {
            "job_name": self.run_name,
            "rebuild_index": self.rebuild_index,
            "env_id": int(native["world"]),
            "episode_in_env": int(native["episode"]),
            "episode_length": int(native["length"]),
            "success": None if success is None else bool(success),
            "terminated": bool(native["terminated"]),
            "truncated": bool(native["truncated"]),
            "seed": self.env.cfg.seed,
            "progress": progress,
            "mdp2": clean_native,
        }
