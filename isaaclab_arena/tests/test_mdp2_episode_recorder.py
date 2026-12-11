# Copyright (c) 2026, The Isaac Lab Arena Project Developers (https://github.com/isaac-sim/IsaacLab-Arena/blob/main/CONTRIBUTORS.md).
# All rights reserved.
#
# SPDX-License-Identifier: Apache-2.0

"""Native Lab episode records retain identity and progress in Arena's JSONL schema."""

import json
from types import SimpleNamespace

import pytest

from isaaclab_arena.evaluation.report_data import build_experiment_summary
from isaaclab_arena.recording.mdp2_episode_recorder import MDP2EpisodeRecorder


def test_completed_native_records_export_once_with_report_progress(tmp_path):
    """Parallel-world records and unknown metric values survive incremental export without duplicate episodes."""
    columns = {
        "world": [2.0],
        "episode": [0.0],
        "length": [100.0],
        "terminated": [1.0],
        "truncated": [0.0],
        "termination/success": [0.0],
        "progress/task": [-1.0],
        "progress/grasp": [0.0],
        "progress/place": [-1.0],
        "progress/score": [0.0],
        "progress/grasp/count": [2.0],
        "peak_force": [float("nan")],
    }
    env = SimpleNamespace(
        cfg=SimpleNamespace(episode_budget=3, seed=42),
        mdp=SimpleNamespace(tasks=[SimpleNamespace(completes={"", "grasp", "place"})]),
        episode_records=lambda: columns,
    )
    path = tmp_path / "episode_results_rebuild4.jsonl"
    recorder = MDP2EpisodeRecorder(SimpleNamespace(unwrapped=env), path, "vials", rebuild_index=4)
    assert recorder.flush_new() == 1
    assert recorder.flush_new() == 0
    next_episode = {
        "world": 0.0,
        "episode": 1.0,
        "length": 300.0,
        "terminated": 1.0,
        "truncated": 0.0,
        "termination/success": 1.0,
        "progress/task": 299.0,
        "progress/grasp": 50.0,
        "progress/place": 299.0,
        "progress/score": 1.0,
        "progress/grasp/count": 1.0,
        "peak_force": 0.3,
    }
    for key, value in next_episode.items():
        columns[key].append(value)
    assert recorder.flush_new() == 1
    assert recorder.flush_new() == 0
    records = [json.loads(line) for line in path.read_text().splitlines()]
    assert [(r["env_id"], r["episode_in_env"], r["rebuild_index"]) for r in records] == [(2, 0, 4), (0, 1, 4)]
    assert [r["success"] for r in records] == [False, True]
    assert records[0]["mdp2"]["peak_force"] is None
    progress = records[0]["progress"]
    assert set(progress["criteria_by_name"]) == {"task", "grasp", "place"}
    assert progress["criteria_by_name"]["grasp"]["is_complete"] is True
    assert progress["criteria_by_name"]["place"]["is_complete"] is False
    assert progress["all_complete"] is False
    assert records[1]["progress"]["all_complete"] is True
    summary = build_experiment_summary(tmp_path, "Native MDP2 records")
    assert summary.num_episodes == 2
    assert summary.overall_success_rate == 0.5
    assert summary.issues == []
    assert {episode.rebuild_index for task in summary.tasks for job in task.jobs for episode in job.episodes} == {4}
    # A new budget cannot silently reuse this recorder's cursor and episode identities.
    for values in columns.values():
        values.clear()
    with pytest.raises(AssertionError, match="restarted"):
        recorder.flush_new()


def test_native_records_without_success_remain_unscored(tmp_path):
    env = SimpleNamespace(
        cfg=SimpleNamespace(episode_budget=1, seed=0),
        mdp=SimpleNamespace(tasks=[]),
        episode_records=lambda: {
            "world": [0.0],
            "episode": [0.0],
            "length": [20.0],
            "terminated": [0.0],
            "truncated": [1.0],
        },
    )
    path = tmp_path / "episode_results.jsonl"
    recorder = MDP2EpisodeRecorder(SimpleNamespace(unwrapped=env), path, "unknown")
    assert recorder.flush_new() == 1
    assert json.loads(path.read_text())["success"] is None
