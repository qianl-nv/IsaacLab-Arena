# Arena CLI integration: Lab extension hooks or a local dispatcher patch

The current branch implements reusable Lab command discovery and automatic Arena task
registration. The lightweight alternative would keep Arena's evaluation command but use an
optional installer to patch Lab's dispatcher, retaining explicit registration callbacks for
Lab training and imitation-learning workflows. Both approaches change Lab; they differ in
where those changes are maintained and how much integration they provide.

Source-inspection baseline, 2026-11-24:

- Arena branch: `qianl/feature/arena-isaaclab-cli`, HEAD `2caa2a9524`.
- Implementation commits: `b4593d4031` adds CLI integration;
  `66fdaa8f82` adds external environment factory discovery.
- Pinned Lab: `53d23c8581ccf4150333e830f89ac05e6380f11a`, a direct child of upstream
  `v3.0.0` (`e3f7d9ff1f5d7f8280de3ece9000b7117f66bcf4`).
- Option A below describes implemented code, with its current limits. Option B is proposed;
  its installer does not exist. This comparison does not report new simulation test results.

The broader [CLI design](isaaclab_cli_design.md) also proposes named YAML discovery and an
evaluation `--task` shortcut. The [external-project design](arena_external_environments_design.md)
proposes unified discovery, project manifests, and authoring catalogues. Those proposals are
not automatically implemented by either CLI option.

## Comparison

| Question | A: Lab extension hooks, implemented on this branch | B: Arena-owned dispatcher patch, proposed |
| --- | --- | --- |
| How does Lab recognize `arena`? | Discover the installed `isaaclab.cli` entry point. | Installer adds a dedicated `arena` branch to Lab's CLI. |
| Lab source changes | Generic CLI discovery plus a task-callback helper and integrations in RSL-RL and demo recording/replay. | Only the top-level CLI needs patching for evaluation. Existing explicit callbacks remain unchanged. |
| Lab dependency | Currently a fork commit carrying the hooks; upstream acceptance would remove that requirement. | Official supported Lab revision plus a local patch applied during setup. |
| Arena evaluation | Existing Experiment Runner, including Python factories and graph YAML. | Same runner and inputs; no second evaluation implementation. |
| RL train/play | Automatic callback for registered Arena factories on the RSL-RL path. | Pass `--external_callback` explicitly on that path. |
| Demo recording/replay | Automatic callback implemented; supply `--task`. | Pass the same explicit callback and `--task`. |
| Mimic annotation/generation | Still uses explicit callbacks. | Same explicit callbacks; no extra Lab changes. |
| External Arena factories | Installed factory entry points are discovered for evaluation and automatic Lab registration. | Retain that discovery for evaluation; the explicit callback discovers them for Lab workflows. |
| Adding another top-level Lab command | Another installed `isaaclab.cli` entry point. | Another patch unless Lab gains generic command discovery. |
| Upgrade cost | Rebase the Lab hook commit until upstreamed. | Check/reapply the local patch when the Lab checkout or runtime image changes. |
| Main benefit | A reusable integration contract and shorter Lab workflow commands. | Smaller Lab change when the immediate requirement is only `isaaclab arena evaluate`. |

Command dispatch and task registration are independent choices. Option A's command discovery
can be adopted without its automatic task callbacks. Conversely, adding automatic callbacks
to Option B would require those additional Lab changes; the small dispatcher patch alone does
not provide them.

## Three distinct discovery mechanisms

| Mechanism | Current role | Needed for the lightweight option? |
| --- | --- | --- |
| `isaaclab.cli` | New Lab hook that discovers command callables, including Arena's `main(argv)`. | No. Metadata may be retained for compatibility with a future Lab version, but stock v3.0.0 does not dispatch it. |
| `isaaclab.tasks` | Existing upstream Lab mechanism that imports installed registration modules. Arena's new module declares Gym placeholders with callback metadata. | The upstream mechanism remains. Arena's current automatic registration entry must be removed or disabled when using stock Lab without the new callback helper. |
| `isaaclab_arena.environments` | Arena-side discovery of external `ArenaEnvironmentFactory` classes, implemented on this branch. | Retain it. It does not depend on Lab's new command or callback hooks. |

Arena's asset, atomic-task, relation, policy, and environment registries also remain. Removing
the new Lab hooks does not remove those registries or restrict evaluation to built-in assets.
The separate external-project proposal would consolidate factory discovery into
`isaaclab.tasks`; that refactor has not happened on this branch.

## Option A: what is implemented

### Lab changes relative to tagged v3.0.0

Paths below are relative to `submodules/IsaacLab/`.

| File | Implemented change | Responsibility |
| --- | --- | --- |
| `source/isaaclab/isaaclab/cli/__init__.py` | Discover `isaaclab.cli` entry points, reject duplicate/built-in command collisions, include extensions in help and runtime bootstrap, forward arguments and exit status. | Route `isaaclab arena ...` to Arena. |
| `source/isaaclab_tasks/isaaclab_tasks/utils/task_registration.py` | Add `run_task_registration_callback(argv)` and the Gym metadata key `task_registration_callback`. Load task modules; prefer an explicit callback, otherwise look up the selected task's callback. Temporarily expose workflow arguments via `sys.argv` and restore it afterwards. | Complete a downstream environment's registration before its configuration is needed. |
| `source/isaaclab_rl/isaaclab_rl/entrypoints/backends/cli_args_rsl_rl.py` | Delegate `register_external_tasks()` to the new helper. Existing RSL-RL train/play call sites already invoke it before preset/configuration lookup. | Enable automatic registration for RSL-RL. |
| `scripts/tools/record_demos.py`, `scripts/tools/replay_demos.py` | Replace explicit-only callback invocation with the shared helper. | Enable automatic registration for those two demo workflows. |
| Three Lab test files | Add CLI-dispatch, task-callback, and RL-entrypoint regression coverage. | Exercise the new contracts; see validation scope below. |

Lab already provides the `isaaclab` console script, `isaaclab.tasks` module discovery,
`teleop record/replay`, and explicit callback support in these workflows. The branch did not
introduce those existing interfaces. The new task helper also does not parse Arena YAML.

### Arena changes

| File or area | Implemented change |
| --- | --- |
| [pyproject.toml](../pyproject.toml) | Publish `arena` under `isaaclab.cli` and Arena's registration module under `isaaclab.tasks`. |
| [cli/entrypoint.py](../isaaclab_arena/cli/entrypoint.py) | Dispatch `evaluate` to the existing Experiment Runner with explicit arguments. |
| [experiment_runner.py](../isaaclab_arena/evaluation/experiment_runner.py), [experiment_runner_cli.py](../isaaclab_arena/evaluation/experiment_runner_cli.py), [legacy_experiment_runner.py](../isaaclab_arena/evaluation/legacy_experiment_runner.py) | Accept forwarded `argv`, add `--experiment-config` as an alias, and restart legacy chunks through the runner module instead of the outer CLI command. |
| [isaaclab_task_registration.py](../isaaclab_arena/environments/isaaclab_task_registration.py), [isaaclab_interop.py](../isaaclab_arena/environments/isaaclab_interop.py) | Declare Gym placeholders for Arena factories; attach the existing environment-building callback; replace a placeholder when that callback builds the environment. |
| [environment_discovery.py](../isaaclab_arena/environments/environment_discovery.py), [environments CLI](../isaaclab_arena_environments/cli.py) | Load installed external factories, check names/types/collisions, and make them available to typed Experiments and Lab discovery. |
| Tests, docs, and run-experiment skill | Cover the new interfaces and use the unified commands. |

The evaluation path is:

```text
uv-selected runtime -> Lab CLI extension discovery -> Arena main(argv)
  -> Experiment Runner -> Python factory or graph-YAML adapter -> ArenaEnvBuilder
```

The automatic Lab workflow path is:

```text
Lab task-module discovery -> Arena factories -> Gym placeholders
  -> selected task callback -> ArenaEnvBuilder builds/registers the real environment
  -> Lab training, recording, or replay
```

Factory loading is not fully lazy: current external discovery imports factory classes. The
later proposal to discover import strings without loading implementations remains separate.

### Implemented does not mean every workflow is supported

- `arena evaluate --experiment-config ...` is implemented. `arena evaluate --task ...` is
  not; neither is automatic indexing of environment YAMLs by their `env_name`.
- The shared task callback is wired into RSL-RL train/play and demo record/replay. It is not
  wired into `teleop run`, Mimic annotation, or Mimic dataset generation; those still need
  explicit callbacks for Arena environments.
- Pass `--task` for automatic replay registration. The helper runs before the replay script
  reads the environment name from the HDF5 dataset; a dataset filename alone does not select
  an Arena callback.
- Recording/replay parse preset arguments before invoking the callback. Ordinary parsing
  defers configuration loading, but task-specific `--help` may inspect configuration earlier.
  Do not treat help/startup behavior as fully verified for these paths without dedicated checks.
- Placeholders currently advertise a generic RSL-RL config for all factories. Discovery is
  not an RL-capability check; the built environment still needs suitable rewards, actions,
  observations, and agent configuration.

## Option B: proposed lightweight implementation

The [RLPT installer](https://github.com/nvidia-isaac/isaac-rlpt/blob/main/example_workflows/isaaclab_gr00t_posttraining/scripts/install.py)
edits Lab's backend dispatch table and symlinks or copies its backend package. It supports
checking and uninstalling the integration. Arena can use the same installation pattern,
but its command belongs in Lab's top-level dispatcher, not the RL backend table.

### Lab changes

Start from a supported official Lab revision, initially tagged v3.0.0. Patch only
`source/isaaclab/isaaclab/cli/__init__.py` for command support:

1. Include `arena` in `runtime_commands` so Lab performs its normal runtime setup first.
2. Add a dedicated branch after that setup, separate from the built-in subcommand block that
   calls `load_external_tasks()`.
3. Add `arena` to top-level help and preserve the child command's exit status.

Conceptual dispatch block, not an applied patch:

```python
if len(sys.argv) > 1 and sys.argv[1] == "arena":
    from isaaclab_arena.cli.entrypoint import main as arena_main

    _exit_on_error(arena_main(sys.argv[2:]))
    return
```

Arena is installed in the same Python runtime, so the bridge can import its entrypoint
directly. No copied launcher, symlinked Arena package, new Lab console script, RL backend,
or new task-registration helper is required. Explicit callback support in Lab stays intact.

### Arena changes relative to the current branch

| Area | Required action |
| --- | --- |
| CLI and Experiment Runner | Keep the existing `main(argv)`, argument alias, and legacy-chunk fixes. |
| New installer | Add an Arena-owned installer, tentatively `scripts/install_arena_cli.py`, with install, `--check`, and `--uninstall` modes. This path/interface is proposed. |
| Lab dependency | Replace the fork pin with the supported official revision when adopting this option, then apply the installer to the Lab source actually used by the runtime. |
| `isaaclab.tasks` metadata | Remove Arena's automatic registration entry for the command-only variant. Its current registration function imports `isaaclab_tasks.utils.task_registration`, absent from stock v3.0.0. Refresh installed package metadata too. Merely reverting the submodule pin would leave an incompatible hook installed. |
| Automatic placeholder code/tests | Remove or separate the automatic-registration module and placeholder-specific tests from this variant. Keep `environment_registration_callback()` and its explicit-callback tests. |
| `isaaclab.cli` metadata | Not required by the patch. It may remain for a future Lab version with generic discovery; the installer must avoid registering `arena` twice. |
| External factory discovery | Retain `isaaclab_arena.environments` and its loader/tests. Evaluation and explicit callbacks use them without the new Lab helper. |
| Setup, workflow docs, and skills | Document the one-time patch and restore explicit callbacks in training, recording, and replay examples that currently omit them. |

The proposed installer must check the Lab layout/version before editing, be idempotent,
reject an incompatible existing `arena` command, preserve unrelated edits, and uninstall
only changes it owns. If a later Lab version already dispatches Arena through entry points,
report that no patch is needed. These are requirements for the new installer, not claims
about RLPT's implementation.

The patch leaves a local modification in the Lab checkout. It must be reapplied or verified
after changing the submodule revision, replacing a runtime, or building a fresh image.
Record the Lab revision and patch version so the installation can be reproduced. Do not
patch one host checkout while running a different installed Lab copy inside Docker.

## User commands and IL interoperability

Examples below assume a prepared native uv runtime, run from the Arena root. Option B
commands describe behavior after its installer and Arena-side adjustments are implemented.
They are not newly executed validation results. In Docker, use the selected container's
runtime with the same workflow arguments and make dataset paths available there.

### Evaluation: the same command for both options

```bash
uv run isaaclab arena evaluate --experiment-config experiment.yaml
```

An illustrative Experiment can select a built-in Python factory and an existing YAML:

```yaml
runs:
  lift_smoke:
    environment:
      type: lift_object
    policy:
      type: zero_action
    rollout_limit:
      num_episodes: 1
  workbench_smoke:
    environment:
      type: isaaclab_arena_environments/workbench_cleanup/task_full_cleanup.yaml
    policy:
      type: zero_action
    rollout_limit:
      num_episodes: 1
```

Both use the same builders, simulation, variations, policy adapters, metrics, and recordings.
Zero-action execution does not imply task completion. Existing direct runners remain usable;
for example, `uv run python -m isaaclab_arena.evaluation.experiment_runner` avoids the new
Lab command integration entirely.

### RL: explicit callback is the difference

```bash
# A: automatic registration on the current branch.
uv run isaaclab train --task lift_object --rl_library rsl_rl \
  --rl_training_mode --num_envs 64 --max_iterations 2

# B: same environment/trainer, with the existing explicit callback.
uv run isaaclab train --task lift_object --rl_library rsl_rl \
  --external_callback isaaclab_arena.environments.isaaclab_interop.environment_registration_callback \
  --rl_training_mode --num_envs 64 --max_iterations 2
```

The same distinction applies to RSL-RL `play`, with its checkpoint/playback arguments.
Neither option supplies an RL formulation for Workbench or guarantees compatibility with
every other Lab training backend.

### IL: recording and replay

```bash
# A: automatic registration; keep the task explicit, including for replay.
uv run isaaclab teleop record --task gear_insertion \
  --teleop_device keyboard --num_demos 1 --viz kit \
  --dataset_file /path/to/datasets/gear.hdf5

uv run isaaclab teleop replay --task gear_insertion \
  --dataset_file /path/to/datasets/gear.hdf5 --viz kit

# B: add the callback to each command.
uv run isaaclab teleop record --task gear_insertion \
  --external_callback isaaclab_arena.environments.isaaclab_interop.environment_registration_callback \
  --teleop_device keyboard --num_demos 1 --viz kit \
  --dataset_file /path/to/datasets/gear.hdf5

uv run isaaclab teleop replay --task gear_insertion \
  --external_callback isaaclab_arena.environments.isaaclab_interop.environment_registration_callback \
  --dataset_file /path/to/datasets/gear.hdf5 --viz kit
```

The dispatcher choice does not change the HDF5 format, task success predicates, recorder
configuration, embodiment, teleoperation device setup, or host device permissions. It changes
how Arena constructs/registers the environment before Lab operates on it. Preserve all
task-specific arguments from the existing workflow when adding or removing a callback flag.

### IL: Mimic annotation and dataset generation

These scripts still require the explicit callback under **both** options. There is no new
`isaaclab arena mimic` command on this branch. For example, using the existing sequential
manipulation workflow and source demonstrations:

```bash
uv run python submodules/IsaacLab/scripts/imitation_learning/isaaclab_mimic/annotate_demos.py \
  --external_callback isaaclab_arena.environments.isaaclab_interop.environment_registration_callback \
  --task put_item_in_fridge_and_close_door --mimic \
  --object ranch_dressing_hope_robolab --embodiment gr1_pink \
  --input_file /path/to/datasets/recorded.hdf5 \
  --output_file /path/to/datasets/annotated.hdf5 --device cpu --viz kit

uv run python submodules/IsaacLab/scripts/imitation_learning/isaaclab_mimic/generate_dataset.py \
  --external_callback isaaclab_arena.environments.isaaclab_interop.environment_registration_callback \
  --task put_item_in_fridge_and_close_door --mimic \
  --object ranch_dressing_hope_robolab --embodiment gr1_pink \
  --input_file /path/to/datasets/annotated.hdf5 \
  --output_file /path/to/datasets/generated.hdf5 \
  --generation_num_trials 1 --num_envs 1 --device cpu
```

The environment must implement the required Mimic observations, subtask signals, and
embodiment interfaces. Neither CLI approach makes arbitrary Arena environments Mimic-ready.
Likewise, `isaaclab teleop run` retains its explicit-callback path under both options; the
current automatic hook covers `record` and `replay`, not every teleoperation command.

Dataset-driven IL trainers that consume the resulting demonstrations are outside this CLI
change. Neither option adds a general IL training backend to `isaaclab train`; that command
uses the selected RL backend here. Evaluating a trained IL policy continues through Arena's
existing policy adapters and Experiment Runner.

## Built-in and external environment implications

### Existing Arena environments

Built-in Python factories retain their names and definitions. Their RL/IL compatibility
comes from the factory, task, and embodiment, not command discovery. Option B does not require
rewriting those environments; it changes the registration flag in Lab workflow commands.

Graph YAML already works through `environment.type` in an Experiment under Option A, and
Option B would reuse that path. Neither implementation automatically exposes every YAML as
a Lab `--task` ID. Current Lab interop looks up a Python factory in `EnvironmentRegistry`.
To use a YAML through Lab training/IL today, a compatible factory/adapter must build it and
provide the workflow's configuration. The proposed shared YAML index/adapter would remove
that per-environment work under either option; automatic callback selection would still
depend on which Lab integration is chosen.

### External Arena packages, including Arena used as a submodule

Both options can retain the current external factory declaration:

```toml
[project.entry-points."isaaclab_arena.environments"]
acme_insertion = "acme_cell.environments:AcmeInsertionEnvironment"
```

The class must derive from `ArenaEnvironmentFactory[Cfg]`, have
`name = "acme_insertion"`, and provide `build(cfg)`. Lab's existing argparse interop also
requires `_legacy_argparse_cfg_type = Cfg` for typed factories. Factory imports should avoid
simulation-dependent work until runtime; configuration/registration discovery can happen
before simulation starts.

Install the external package in the same runtime as Arena, even when Arena is a submodule:

```bash
# From the Arena root, after preparing Arena and project-specific dependencies.
uv pip install --python .venv/bin/python --no-deps --editable /path/to/customer_project

# Reuse that environment explicitly when launching from elsewhere.
uv run --no-sync --project "$ARENA_ROOT" isaaclab arena evaluate \
  --experiment-config /path/to/customer_project/experiments/insertion.yaml
```

The Experiment uses `environment.type: acme_insertion`. Here uv's `--project` selects the
Python runtime; it is not the proposed Arena `project.yaml` manifest. A source submodule or
`PYTHONPATH` alone does not publish installed entry-point metadata. In Docker, install the
customer package into the container runtime as well.

| External workflow | A: current branch | B: proposed lightweight option |
| --- | --- | --- |
| Typed Experiment evaluation | Select the installed factory by name. | Identical. |
| RSL-RL training/playback | Arena discovers the factory and declares the task callback automatically. | Add the Arena callback explicitly; it discovers the installed factory. |
| Demo record/replay | Automatic callback when the factory is discoverable and `--task` is supplied. | Explicit Arena callback plus `--task`. |
| Mimic annotation/generation | Explicit callback plus an environment with Mimic support. | Identical. |
| Legacy class-path loading | Direct argparse runners/callback can use `--external_environment_class_path`; legacy-only factories lack the typed config needed by Experiments. | Retain the same compatibility path. |
| Customer assets/tasks/policies and graph YAML | Customer code must register its components before the relevant schema/build step. | Same requirement; the command patch does not register components. |
| Arbitrary existing Lab/Gym environment | Needs an Arena adapter before participating in Arena evaluation/graph authoring. | Same requirement. |

Neither option currently implements a project manifest, project-scoped authoring catalogue,
or staged validation of customer USDs, physics, metrics, and policies. Nor does either move
Workbench into `examples/external_project`. Those are independent changes described in the
[external-project proposal](arena_external_environments_design.md).

For that future proposal, a unified `isaaclab.tasks` registration module could still be
loaded by Arena in Option B. However, that alone would not make stock Lab invoke an Arena
task callback automatically: Lab workflows would retain explicit callbacks unless their
integration is extended. Factory discovery and automatic execution of a callback are
different contracts.

## Setup, validation, and recommendation

Both options use Lab's existing console script and Arena's current uv dependency/source
mappings. No new uv feature is required. Option A needs the Lab hook revision and refreshed
package metadata. Option B additionally needs a successful patch/check against the Lab
checkout used by the runtime. Host setup cannot substitute for installation inside a
separate Docker runtime.

Current coverage includes Arena's `test_experiment_runner.py`, `test_isaaclab_interop.py`,
and `test_external_environment_discovery.py`, plus Lab's
`test_installed_workflow_entrypoints.py`, `test_entrypoints.py`, and
`test_task_registration.py`. This document records source inspection, not a fresh pass of
those tests or of all example commands.

Before adopting Option B, check the following against stock Lab plus the patch:

1. Install twice, check, uninstall, and reinstall without losing unrelated Lab edits; reject
   unsupported layouts and handle an already-supported upstream command.
2. Verify help, argument forwarding, nonzero exit status, and runtime bootstrap. Ensure
   selecting `arena` does not trigger the removed automatic task module.
3. Evaluate one built-in Python environment, one graph YAML, and one installed external
   factory; verify legacy chunk execution and recorded outputs still use the correct runner.
4. Run an RL smoke test and record/replay a small demonstration through explicit callbacks.
   Check task-specific help and preserve environment/Hydra arguments.
5. Annotate/generate a small Mimic dataset with a supported environment. Exercise an external
   factory through the same workflows only when it declares the required capabilities.
6. Repeat installation/startup checks in the supported native and Docker setups. Verify
   a new checkout/image receives the patch reproducibly.

For the immediate goal of exposing Arena evaluation as `uv run isaaclab arena evaluate`,
Option B is sufficient and reduces the required Lab source changes. Keep external factory
discovery and explicit RL/IL callbacks, and treat the installer as part of runtime setup.

For the broader goal of selecting Arena and customer environments by name across Lab
workflows without callback flags, Option A provides the relevant reusable hooks. Upstream
the CLI extension and task-callback changes separately, then extend workflow coverage and
YAML selection with explicit tests. A small dispatcher patch is not a substitute for that
automatic-registration contract.
