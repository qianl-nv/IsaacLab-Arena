# Arena MDP2 Migration and Shared Lab Authoring Components

## Motivation

Arena and Lab currently overlap in environment execution, task composition, progress tracking, reset events, and episode accounting. Arena also provides reusable task, embodiment, and scene authoring abstractions, but those abstractions are coupled to Arena-specific assets and manager-based runtime interfaces.

Migrate Arena to Lab’s MDP2 runtime first, then move the generic authoring base classes and component assembly into Lab. Arena should retain its environment library, specialized integrations, and evaluation workflows while using Lab’s common authoring and execution infrastructure.

This is a follow-up to [evaluating Lab environments with Arena](arena_lab_environment_unification.md). Loading a registered Lab MDP2 environment for evaluation does not require that environment to adopt these authoring abstractions.

## Goals

- Migrate Arena tasks, robot controls, runtime variations, progress tracking, and episode accounting to native MDP2 mechanisms while preserving environment and policy semantics.
- Preserve task, embodiment, and scene as useful authoring roles, with a common way to contribute scene configuration and MDP2 fragments.
- After migration, move their generic base contracts and environment assembly into Lab without introducing a Lab-to-Arena dependency.
- Keep concrete Arena environments and components usable through compatibility adapters during the transition.
- Preserve Arena's environment YAML as an authoring interface for those components; switching runtime or base-class ownership should not require rewriting environment definitions.
- Reduce duplicate runtime and recording implementations after the corresponding MDP2 paths are validated.
- Keep Arena responsible for policy orchestration, experiments, benchmark protocols, and evaluation reports.

## Non-Goals

- Move every Arena task, robot implementation, asset, or environment into Lab.
- Deprecate Arena's environment YAML schema merely because its components migrate to MDP2 or inherit Lab base classes.
- Require existing Lab environments to be rewritten into task/embodiment/scene classes.
- Replace native `MDP2RLEnvCfg`, `InteractiveSceneCfg`, Gym registration, or Lab training workflows with another runtime.
- Move the placement solver, the entire Arena asset hierarchy, or all teleoperation/Mimic integrations as a prerequisite. Their shared interfaces can be extracted separately where necessary.
- Infer spatial relations, valid randomization ranges, or policy compatibility automatically from scene entity names.
- Remove the manager-based path before required tasks, backends, sensors, and workflows have validated replacements.

## High-level APIs

The migration has two phases. Examples using current MDP2 primitives are distinguished from proposed shared-authoring APIs; new authoring names below are illustrative and do not exist in Lab today.

### Phase 1: Arena components produce MDP2 fragments

Keep the existing Arena environment definitions and component ownership. Replace separate manager configuration getters with MDP2 fragments as each component is migrated:

```python
from isaaclab_experimental import mdp2
from isaaclab_experimental.envs import MDP2RLEnvCfg

controls = embodiment.get_mdp2_task_cfg()
goal = task.get_mdp2_task_cfg()
assert controls is not None and goal is not None

cfg = MDP2RLEnvCfg(
    scene=scene_cfg,
    task=mdp2.compose(controls, goal, *runtime_variation_fragments),
    sim=sim_cfg,
    decimation=decimation,
)
```

The current [`ArenaMDP2EnvBuilder`](../isaaclab_arena/mdp2/env_builder.py) already demonstrates this direction, including pooled placement and supported variations. It still inherits the Arena builder and uses Arena-owned components; it is not yet the shared Lab authoring layer.

| Current Arena responsibility | MDP2 migration |
| --- | --- |
| Atomic predicates and temporal completion | Quantities and milestones with equivalent thresholds and hold semantics. |
| Sequential and parallel composites | Native task trees using `sequence()` and `compose(require=...)`. |
| Diagnostic progress and repeated observations | Tracked milestones and repeat counts/events, separate from required success. |
| Action, observation, reward, and reset configuration | MDP2 terms/fragments bound to explicit scene entities. |
| Episode limits and completion counters | Native episode budgets and completed-episode records for evaluation. |
| Episode recorder terms | Recorded quantities for native metrics, plus an Arena exporter for report output. |

The migration must preserve reset initialization and task-transition behavior, not only replace class names. In particular, current-state validity, historical completion, and stage activation must remain explicit.

### Variations and episode recording

Represent each runtime variation as a reset event plus recorded sampled values. Preserve build-time variation as a separate preparation step before scene construction; asset replacement and geometry changes cannot be reduced to an ordinary runtime reset event.

```python
from isaaclab_arena.mdp2.variations import object_mass_task

mass = object_mass_task(
    event="pick_up_object_mass",
    asset_name="pick_up_object",
    low=0.08, high=0.12, recompute_inertia=True, seed=42,
)
cfg.task = mdp2.compose(cfg.task, mass)  # Before environment construction.
cfg.episode_budget = 32
```

Lab executes the events and captures completion outcomes, progress, and recorded quantities. Arena exports completed native rows into its episode JSONL and reports. The existing [`MDP2EpisodeRecorder`](../isaaclab_arena/recording/mdp2_episode_recorder.py) is a proof implementation of this adapter, not a complete replacement for all current recorder terms or task-tree reporting.

A common JSONL writer can be shared by manager-based and MDP2 record adapters during migration. Do not attach the existing manager recorder unchanged: it depends on Arena environment APIs and pre-reset callbacks, whereas MDP2 preserves completed rows before autoreset.

### Phase 2: Shared authoring base classes in Lab

After Phase 1 validation, extract the generic contracts behind `TaskBase`, `EmbodimentBase`, and `Scene` into Lab. Each component contributes scene configuration and an MDP2 fragment; optional capabilities are separate interfaces rather than mandatory dependencies of every base class.

The minimum common contract could be:

```python
from typing import Protocol
from isaaclab.scene import InteractiveSceneCfg
from isaaclab_experimental import mdp2

# Proposed authoring contract, not an existing Lab API.
class AuthoringComponent(Protocol):
    def get_scene_cfg(self) -> InteractiveSceneCfg | None: ...
    def get_mdp2_task_cfg(self) -> mdp2.TaskCfg: ...
```

Lab’s task, embodiment, and scene base classes would implement this shared contract and add only their generic role-specific helpers. The builder would combine contributions and validate bindings. `mdp2.compose()` combines MDP fragments; **scene configuration merging is additional authoring functionality that Lab must implement**.

Concrete Arena components could then use the proposed Lab builder:

```python
# Proposed Lab API; concrete components remain in Arena.
from isaaclab_experimental.authoring import build_env_cfg

cfg = build_env_cfg(
    scene=MapleTableScene(),
    embodiment=DroidEmbodiment(),
    task=PickAndPlaceTask(
        pick_object="pick_up_object",
        destination="destination_location",
    ),
    sim=sim_cfg,
    decimation=decimation,
)
# cfg is an ordinary MDP2RLEnvCfg, usable with Lab training or Arena evaluation.
```

The builder must reject duplicate scene ownership and conflicting term definitions, validate required entity references, and establish initialization order. Shared entities are referenced through bindings rather than spawned again by each component. Task-specific sensors can remain contributions of the task; the roles do not impose exclusive ownership of every kind of MDP term.

### Extension points and ownership

Existing API examples below refer to the current checkouts. **Proposed** APIs require implementation; `isaaclab_experimental.authoring` is an illustrative namespace. Calls with `...` abbreviate their configuration arguments.

| Layer | Lab responsibility and API examples after extraction | Arena responsibility and API examples |
| --- | --- | --- |
| Runtime | Physics integration and task execution: `MDP2RLEnv(cfg=cfg)`, `env.step(actions)`. Composition/progress: `mdp2.sequence(pick=..., place=...)`, `mdp2.progress.place.done`. | Experiment scheduling: `execute_experiment(experiment_cfg, output_dir)`. Policy orchestration through `PolicyBase.get_action(env, obs)` and policy-specific adapters. Native MDP2 dispatch still needs integration. |
| Authoring | **Proposed:** shared `TaskBase`, `EmbodimentBase`, and `SceneBase`; `build_env_cfg(scene=..., embodiment=..., task=..., sim=..., decimation=...)`. **Proposed:** `compose_scene(...)` assembles scene entries; existing `mdp2.compose(...)` assembles MDP fragments. | Concrete implementations such as `GearInsertionTask(...)`, `PickAndPlaceTask(...)`, and DROID components. Their `get_scene_cfg()` and `get_mdp2_task_cfg()` supply the shared builder's inputs. |
| Variations | Existing reset/recording primitives: `mdp.variation(name, target, subset, mdp.Uniform(low, high))`, `mdp2.Event(...)`, `mdp2.Quantity(..., record=True)`. Generic authoring hooks are **proposed**. | Specialized factories such as `object_mass_task(...)`; experiment selections in `run_cfg.variations`. Attach supported fragments with `cfg.task = mdp2.compose(cfg.task, variation)`. Generic Lab capability discovery is still to implement. |
| Recording | Configure `cfg.episode_budget = 32`; obtain completed rows with `env.unwrapped.episode_records()`. For repeated completions, enable `cfg.record_episode_events` and read `episode_events()`. | `MDP2EpisodeRecorder(env, path, run_name=...)` and `recorder.flush_new()` translate native rows and add run/rebuild identity. `build_report(output_dir)` and KPI exporters analyze the outputs. |
| Placement and robot capabilities | Existing reset infrastructure: `mdp.reset_to_states` and `mdp.FromTask(generator, num_states=256)`. Shared geometry, placement, and robot-capability contracts are **proposed**, not existing Lab relation-solver APIs. | Existing relations and solver: `cube.add_relation(On(table_ref))`, `placer.place(assets, num_envs=8)`. `make_layout_task_cfg(sampler, pool_size=256)` applies pooled layouts in MDP2. These implementations remain in Arena until separately migrated. |
| User workflows | Gym registration: `gym.register(id=..., entry_point="isaaclab_experimental.envs:MDP2RLEnv", kwargs=...)`. Lab's existing `train.py` / `play.py` consume registered task IDs. | Environment catalogues, agentic authoring, domain YAML, benchmark suites, policy integrations, and cloud evaluation. For example, `read_untyped_experiment("experiment.yaml")` reads experiment selections; OpenPI/VLM/GR00T integrations supply evaluation policies. |

The resulting boundary is visible in a short example. The Lab authoring imports are **proposed**; the Arena variation and recorder factories already exist:

```python
import gymnasium as gym
from isaaclab_experimental import mdp2
from isaaclab_experimental.authoring import build_env_cfg  # Proposed.
from isaaclab_arena.mdp2.variations import object_mass_task
from isaaclab_arena.recording.mdp2_episode_recorder import MDP2EpisodeRecorder

# Lab assembles the concrete components supplied by Arena.
cfg = build_env_cfg(
    scene=maple_scene, embodiment=droid, task=pick_and_place,
    sim=sim_cfg, decimation=decimation,
)
# Arena selects evaluation conditions; Lab executes their MDP2 fragment.
variation = object_mass_task(
    event="eval_mass", asset_name="pick_up_object",
    low=0.08, high=0.12, recompute_inertia=True, seed=42,
)
cfg.task = mdp2.compose(cfg.task, variation)
cfg.episode_budget = 32
env = gym.make(task_id, cfg=cfg)  # task_id is registered to MDP2RLEnv.
# Arena exports the native episode data after evaluation steps.
recorder = MDP2EpisodeRecorder(env, "episode_results.jsonl", run_name="baseline")
recorder.flush_new()
```

This illustrates ownership rather than a full rollout: policy loading, stepping, final flushing, and resource cleanup follow the evaluation runner's lifecycle.

The extracted Lab layer must not import Arena registries, policy classes, camera wrappers, or asset subclasses. In particular, the current `EmbodimentBase` inherits `PlaceableAsset`, and `Scene` expects Arena assets. Those dependencies require separation, not just import-path changes.

### Execution and compatibility

1. An Arena environment factory selects its concrete scene, embodiment, and task components.
2. During Phase 1, Arena’s MDP2 builder prepares them. After extraction, the shared Lab builder performs generic assembly and returns `MDP2RLEnvCfg`.
3. Explicit build-time variations and optional placement preparation run before the configuration is finalized; reset fragments are attached before environment construction. Geometry-dependent preparation is repeated when its inputs change.
4. Lab constructs and executes the environment. The same action/observation contract is used for training and policy evaluation.
5. Arena selects policies and experiment conditions, exports completed episode records, and generates reports.

Keep Arena's environment YAML and component selectors as supported authoring interfaces. The YAML loader still constructs Arena's concrete scene, task, and embodiment classes; those classes contribute configurations to the MDP2 builder and later use the shared Lab bases. The schema describes the environment, not which runtime implements it.

Use temporary compatibility adapters for relocated Python imports and legacy manager-specific hooks. Any YAML field tied specifically to a retired manager feature needs an explicit equivalent or a targeted migration, rather than deprecation of the whole schema. Keep legacy manager behavior in Arena adapters rather than moving those hooks into the new Lab base classes. Deprecate redundant runtime APIs only after their replacements cover the required workflows.

## What’s Missing

### Phase 1: Complete and validate MDP2 migration

- Migrate remaining tasks and embodiments, including task-target switching, composite semantics, task-specific metrics, and any required transition behavior.
- Integrate MDP2 construction and native rollout/recording into Experiment Runner; the standalone native evaluator does not provide that integration.
- Add task-tree and repeated-event export/report support, plus supported variation and placement recording/replay. Preserve explicit success mappings and incomplete child progress.
- Validate supported physics/rendering combinations and policy camera behavior. The current Arena MDP2 builder requires Newton and Newton Warp cameras when cameras are present; required PhysX/RTX workflows need an agreed migration path.
- Establish semantic regression coverage: observations/actions, trained-checkpoint playback, success/failure thresholds, stage ordering, temporal holds, partial resets, exact episode budgets, and supported reset/replay behavior.

Phase 1 is complete for a workflow when it can use MDP2 without losing its required behavior. The vial validation demonstrates checkpoint interoperability and basic record export; it does not establish parity for the full Arena environment library.

### Phase 2: Extract the shared authoring layer

- Agree on the component contracts, entity-binding model, and Lab package location. Avoid introducing a second task-execution model alongside `TaskCfg`.
- Implement scene-entry assembly and conflict validation, with explicit ordering for preparation and reset contributions.
- Separate generic robot/scene capabilities from Arena-specific placement, asset, camera, Mimic, and recorder dependencies. Introduce only the neutral interfaces needed by the shared layer.
- Move the cleaned base classes and builder, then adapt concrete Arena components to use them. Preserve compatibility while both repositories transition.
- Verify assembled scene contents, component substitution, policy interfaces, and representative task outcomes through both Lab training and Arena evaluation.

This should be several coordinated changes: first finish runtime migration, then extract contracts and assembly, then update Arena consumers and retire duplicates. Relocating cleaned classes is moderate work; retaining all current class behavior or moving the entire placement/asset stack would substantially enlarge the scope.

## Open Questions

- What MDP2 API stability and backend/rendering coverage are required before switching Arena defaults and moving the shared bases?
- Should Lab expose three role-specific base classes, one common component protocol with role helpers, or both? What is the smallest useful contract?
- How should Lab represent scene fragments and explicit entity renaming without requiring Arena’s asset wrappers?
- Which robot, camera, teleoperation, and Mimic capabilities belong in generic Lab interfaces versus optional downstream adapters?
- Should generic variation descriptors and placement interfaces move alongside the authoring layer or in separate follow-ups?
- What compatibility window and deprecation criteria should apply to relocated Python imports and legacy manager-specific APIs? Which individual YAML fields, if any, require a targeted migration while preserving the environment authoring schema?
