# Evaluate Lab Environment with Arena

## Motivation

Users want to define an environment in the Lab for training (RL/RL post-training), then evaluate the same environment and trained policy with Arena.
The focus here is utilizing Arena’s evaluation tools to provide policy insights for a pre-existing Lab environment.

## Goals

- A subset of environments defined in Lab (for example utilizing MDP2RLEnv) can be evaluated with Arena without modification, using Arena's experiment runner. The evaluation should generate the same per-episode progress and success logs as evaluations of existing Arena environments.
- When the Lab environment’s scene supports variations, Arena evaluation should be able to run with configured variations.

## No-Goals

- Arena environments should be usable with Lab’s training. This already works with the current interoperability, so it is a no-op for this design.
- Support all Lab environments for Arena evaluation. Legacy Lab environments not utilizing MDP2 will not be supported.
- Every Arena feature works automatically in a Lab environment. Relation solving, for example, requires additional semantic and geometry metadata that the raw Lab environment doesn’t have; feature-specific adapters are opt-in.
- Refactoring the Lab environment to utilize Arena’s modular design for scene, embodiment, and task classes is not relevant in this workflow. If reusability of the components is a concern as Lab environments scale, migrating to Arena’s environment definition would be the right approach.

## High-level APIs

Proposed user workflow: define and register the environment in Lab using MDP2RLEnv, select its Gym ID in Arena, and evaluate it with Arena’s environment runner. The same MDP2RLEnvCfg and task semantics are used for Lab training and Arena evaluation.

Illustrative Lab registration (the environment and agent configs are Lab-owned):

```python
import gymnasium as gym

gym.register(
    id="Lab-PickPlace-MDP2-v0",
    entry_point="isaaclab_experimental.envs:MDP2RLEnv",
    kwargs={
        "env_cfg_entry_point": "my_tasks.pick_place:PickPlaceEnvCfg",
        "rsl_rl_cfg_entry_point": "my_tasks.agents:PPORunnerCfg",
    },
)
```

Arena selects that registration and checkpoint. The `lab_registered` and `rl_checkpoint` selectors below are proposed runner interfaces:

```yaml
shared:
  environment:
    type: lab_registered
    task_id: Lab-PickPlace-MDP2-v0
  policy:
    type: rl_checkpoint
    framework: rsl_rl
    checkpoint: /models/pick_place/model.pt
  environment_builder: {num_envs: 8, seed: 42}
  rollout_limit: {num_episodes: 32}
runs:
  baseline: {}
```

### Recording Task Success/Progress

Lab MDP2 provides task composition, progress tracking, and episode accounting in Lab’s runtime.

Arena’s evaluation loop needs an `MDP2EpisodeRecorder` to read MDP2 episode records from unwrapped Lab environments (`env.episode_records()` containing `"termination/success"` / `"progress"` fields) and write them to Arena’s episode JSONL.

With `cfg` resolved from the Lab registration, enable the global episode budget before construction and attach Arena’s exporter:

```python
from isaaclab_arena.recording.mdp2_episode_recorder import MDP2EpisodeRecorder

cfg.episode_budget = 32  # Total across all parallel environments.
env = gym.make(task_id, cfg=cfg)
recorder = MDP2EpisodeRecorder(env, "episode_results.jsonl", run_name="baseline")
# After each evaluation step, outside graph capture:
recorder.flush_new()  # Reads env.unwrapped.episode_records(); exports new rows.
```

Lab remains authoritative for completion. `termination/success` exists when the task declares a termination named `success`; `progress/<task_path>` records completion steps, including sequential/composite subtasks.

### Variations

MDP2 already provides `mdp.variation`, which creates a reset-event/recorded-quantity fragment with `Uniform`, `Choice`, and `Replay` samplers.
Arena’s EnvBuilder can additionally add new variations requested in `experiment.yaml` using `cfg.task = mdp2.compose(cfg.task, new_variation)`.

For example, an explicitly requested mass variation can bind to the existing Lab scene key `pick_up_object`:

```python
from isaaclab_experimental import mdp2
from isaaclab_arena.mdp2.variations import object_mass_task

new_variation = object_mass_task(
    event="arena_object_mass", asset_name="pick_up_object",
    low=0.08, high=0.12, recompute_inertia=True, seed=42,
)
cfg.task = mdp2.compose(cfg.task, new_variation)  # Before gym.make().
```

The fragment samples/applies mass on reset and records its value. Arena must validate the target/backend and conflicting reset writers; generic runner attachment has yet to be implemented.

### Relation Placement

This cannot be supported in a Lab environment without declared relations.

## What’s Missing

## Open Questions

- MDP2’s ([doc](https://docs.google.com/document/d/1jsZeH9-VLeAizRcqCeqYLhQX9-WBehf_NKspdW8-Dmo/edit?tab=t.0), [code](https://github.com/isaac-sim/IsaacLab/tree/56d104355c91b8fecafde5f060761e7f30a0121b/source/isaaclab_experimental/isaaclab_experimental/envs)) scope and timeline (moving out of experimental? Support for PhysX+RTX?)
  - When should Arena start fully migrating to MDP2?
- MDP2 provides event cfg fragment/merge. How about scene cfg composition?
