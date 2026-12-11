# Copyright (c) 2026, The Isaac Lab Arena Project Developers (https://github.com/isaac-sim/IsaacLab-Arena/blob/main/CONTRIBUTORS.md).
# All rights reserved.
#
# SPDX-License-Identifier: Apache-2.0

"""Evaluate a registered native Lab MDP2 task and export Arena-compatible episode JSONL."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> None:
    """Load the task and optional RL checkpoint, then record an exact global episode budget."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", required=True)
    parser.add_argument("--checkpoint", type=Path)
    parser.add_argument("--num_envs", type=int, default=4)
    parser.add_argument("--episodes", type=int, default=8)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--train_env_cfg",
        action="store_true",
        help="Use training resets and randomization instead of the task's playback configuration.",
    )
    parser.add_argument("--output_dir", type=Path, required=True)
    args, overrides = parser.parse_known_args()
    assert args.num_envs > 0 and args.episodes > 0, "Environment and episode counts must be positive"

    import gymnasium as gym
    import torch

    import warp as wp

    wp.config.enable_backward = False
    import isaaclab_tasks  # noqa: F401
    from isaaclab_experimental.envs import MDP2RLEnvCfg
    from isaaclab_tasks.utils import resolve_task_config

    from isaaclab_arena.recording.mdp2_episode_recorder import MDP2EpisodeRecorder

    cfg, agent_cfg = resolve_task_config(
        args.task,
        "rsl_rl_cfg_entry_point",
        play_mode=not args.train_env_cfg,
        overrides=[
            f"env.scene.num_envs={args.num_envs}",
            f"env.seed={args.seed}",
            *overrides,
        ],
    )
    assert isinstance(cfg, MDP2RLEnvCfg), "This evaluator requires a registered native MDP2 task"
    cfg.episode_budget = args.episodes
    cfg.sim.visualizer_cfgs = []
    args.output_dir.mkdir(parents=True, exist_ok=True)
    if args.checkpoint is not None:
        from isaaclab_rl.entrypoints.backends.runner_rsl_rl import configure_rsl_rl_env_cfg

        configure_rsl_rl_env_cfg(cfg, agent_cfg, inference=True)
    env = gym.make(args.task, cfg=cfg)
    recorder = None
    try:
        native = env.unwrapped
        if args.checkpoint is not None:
            from isaaclab_rl.entrypoints.backends.runner_rsl_rl import create_rsl_rl_runner, wrap_rsl_rl_env

            assert args.checkpoint.is_file(), f"Checkpoint not found: {args.checkpoint}"
            wrapped = wrap_rsl_rl_env(env, agent_cfg)
            runner = create_rsl_rl_runner(wrapped, agent_cfg, inference=True)
            runner.load(str(args.checkpoint), map_location=agent_cfg.device)
            policy = runner.get_inference_policy(device=native.device)
            # Match Lab play --evaluate: the wrapper initializes once, then evaluation resets explicitly.
            obs, _ = wrapped.reset()
        else:
            wrapped = None
            obs, _ = env.reset()
            actions = torch.zeros(
                native.num_envs,
                native.single_action_space.shape[0],
                device=native.device,
            )
        recorder = MDP2EpisodeRecorder(
            env,
            args.output_dir / "episode_results.jsonl",
            run_name=args.task,
        )
        while native.episodes_completed < args.episodes:
            with torch.inference_mode():
                if wrapped is not None:
                    obs, _, dones, _ = wrapped.step(policy(obs))
                    policy.reset(dones)
                else:
                    obs, *_ = env.step(actions)
            if recorder.flush_new():
                records = native.episode_records()
                completed = native.episodes_completed
                successes = int(records["termination/success"].sum()) if "termination/success" in records else None
                print(
                    f"Completed {completed}/{args.episodes}; successes={successes}",
                    flush=True,
                )
        records = native.episode_records()
        summary = {
            "task": args.task,
            "checkpoint": str(args.checkpoint) if args.checkpoint else None,
            "reset_configuration": "training" if args.train_env_cfg else "playback",
            "episodes": native.episodes_completed,
            "success_rate": float(records["termination/success"].mean()) if "termination/success" in records else None,
            "completion_rates": {key: float((records[key] >= 0).float().mean()) for key in recorder.completion_keys},
        }
        (args.output_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        print(json.dumps(summary, indent=2), flush=True)
        from isaaclab_arena.visualization.report import build_report

        report = build_report(args.output_dir, title=f"Native Lab MDP2 evaluation: {args.task}")
        print(f"Arena report: {report}", flush=True)
    finally:
        try:
            if recorder is not None:
                recorder.flush_new()
        finally:
            env.close()


if __name__ == "__main__":
    main()
