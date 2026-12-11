# External Arena environments and project registration

Implementation baseline: Arena `2caa2a9524`, rebased onto main `d1f583e2db`, and its pinned
Isaac Lab commit `53d23c8581`. Unified task discovery and project loading are proposed; the
branch currently implements separate environment entry-point discovery and automatic Lab
registration callbacks.

This proposal covers external assets, tasks, policies, and environments used by Arena.
[Unifying Arena workflows under the Isaac Lab CLI](isaaclab_cli_design.md) covers command
dispatch separately. The CLI extension can be implemented without the project loader or
registration refactors described here.

[CLI integration options](arena_cli_integration_options.md) compares the current Lab hooks
with a lightweight dispatcher patch and explains the implications for external factories,
training, recording, replay, and Mimic workflows.

## Motivation

Align this design with the
[External Customer Projects for Arena Agentic Authoring proposal](https://docs.google.com/document/d/1fCEZzDbeasROZRDT5d9uHfVOJ3PpIxCnrjfDmDpmZ-E/edit?tab=t.0):
keep Arena as an unmodified, pinned dependency or submodule, install the customer's Python
package into the same runtime, and pass one explicit project context through authoring and
execution. Entry points discover installed environment factories; the proposed `project.yaml`
selects component registration modules and the vocabulary available to the agent. These serve
different purposes and should share the existing registries rather than introduce a second
registration system.

This branch already discovers external **environment factories** through a separate group;
the design below consolidates that discovery into `isaaclab.tasks`. It does not yet load a
project manifest, expose customer components consistently to authoring, or make every external
factory trainable. The shared declaration helper, Arena `--project` options, and project-loading
interfaces are proposed, not commands verified by the current patch.

## Goals

- Discover customer environments through Lab's existing `isaaclab.tasks` entry points.
- Run registered Arena environments through Lab workflows without an explicit
  `--external_callback`, while preserving that existing option.
- Share project registration and catalogue selection across authoring, validation, and execution.
- Support customer-owned packages with Arena as a pinned dependency or Git submodule.
- Keep discovery lightweight and defer simulation-dependent construction.

## Unified environment discovery

Arena and external packages publish registration modules in the same entry-point group.
Arena publishes:

```toml
[project.entry-points."isaaclab.tasks"]
arena = "isaaclab_arena.environments.isaaclab_task_registration"
```

An external package publishes:

```toml
[project.entry-points."isaaclab.tasks"]
my_package = "my_package.task_registration"
```

The entry-point name identifies a registration module, not an individual environment. One
module can declare several environments, each with its own unique name. Install the external
package into the Python runtime used to launch Arena. Arena may remain an unmodified Git
submodule; both packages must be installed in the selected uv environment or container.
Checking out a submodule or adding it to `PYTHONPATH` alone does not install entry-point metadata.

Registration modules call a proposed lightweight `register_arena_environment(name=...,
factory=...)` helper. It stores the factory's import string in Arena's internal discovery
metadata and registers a Gym placeholder with Arena's construction callback. It does not
import the factory or its configuration. At runtime, Arena loads the selected factory,
checks its `name`, and registers the typed configuration declared by
`ArenaEnvironmentFactory[Cfg]` in the existing `EnvironmentRegistry`.

This replaces the branch's separate `isaaclab_arena.environments` entry-point group. Keep
Lab's existing module-import contract; do not make `isaaclab.tasks` sometimes return modules
and sometimes factory classes. Existing non-Arena Lab registration modules continue to work.

## Execution

- **Arena evaluation:** before typed configuration decoding, Experiment Runner uses Lab's
  `load_external_tasks()` to import the same registration modules, then loads project
  components and the selected factory/config types at the safe runtime stage. This adds
  project discovery to the runner; the CLI extension only dispatches the command to it.
- **Lab workflows:** Lab's `load_external_tasks()` imports those registration modules, whose
  Arena helper registers Gym placeholders containing `task_registration_callback`.
  Lab invokes the selected task's callback before loading its full configuration. Arena
  constructs and registers the environment, consumes its arguments, and returns the arguments
  remaining for Lab/Hydra. An explicit `--external_callback` takes precedence.

Discovery imports registration modules only; factory loading and construction remain deferred.
The helper must not recursively invoke discovery or depend on entry-point import order.
Repeated discovery uses Python's module cache and idempotent declarations. Arena evaluation
selects only Arena-declared factories; an ordinary Lab Gym registration is not automatically
an Arena environment factory.

The automatic callback is needed by this lazy-placeholder approach, not by Lab environment
registration in general. Lab's built-in examples already provide their environment and agent
configuration entry points through `gym.register()`. Adapting Arena to that pattern instead
would require separating configuration creation from simulation-dependent construction.

## Supported extension contracts

| Customer extension | Existing contract to reuse | Required external-project support |
| --- | --- | --- |
| Assets and embodiments | `@register_asset`, `@register_asset_factory`, `AssetRegistry` | Import selected project modules before looking up YAML names. Preserve USD URLs, prim references, variants, collision settings, actuators, and affordances. Embodiments use this same registry. |
| Atomic and composite tasks | `@register_task`, `TaskRegistry`, `TaskBase` | Register customer predicates and metrics; graph-exposed tasks must accept `task_description` and describe constructor/reference types. Preserve `TaskBase.get_metrics()`; no new metric registry is needed. |
| Spatial relations | `@register_object_relation`, `ObjectRelationLibraryRegistry` | Use the same selected relation names and parameter schemas for authoring, spec validation, and construction. |
| Named environments | `ArenaEnvironmentFactory[Cfg]`, `@register_environment`, Lab's `isaaclab.tasks` | Add the shared lazy declaration helper; registration modules declare names/import strings and Gym placeholders. Load the selected factory and its typed configuration after project registration. |
| Evaluation policies | `@register_policy`, `PolicyBase[Cfg]`, `PolicyRegistry` | Load custom policy/config registrations before Experiment YAML decoding; validate observation/action semantics separately. |
| RL training configuration | `IsaacLabArenaEnvironment.rl_framework_entry_point` and `rl_policy_cfg` | Supply the customer's actual RL configuration and task rewards; expose only supported training backends. This is separate from an Arena evaluation policy. |
| Authoring catalogue | Existing asset/task/relation catalogue builders | Apply the manifest's selection instead of relying on the built-in prompt defaults. Include supported scene assets such as lights and validate HDR references separately. |

An Arena atomic task name, such as `AcmeInsertionTask`, is not a Lab Gym environment ID.
`isaaclab train --task acme_insertion` selects a complete registered environment factory,
which constructs its scene, embodiment, task, and training configuration. Installing a
custom task or asset alone cannot make that training command work.

## One project loader, with discovery separated from runtime imports

Add a core project-loading module, for example `isaaclab_arena/projects/project_context.py`,
used by both CLI paths and the authoring tools. Its proposed responsibilities are:

1. **Read project metadata before simulation startup.** Parse `--project`, validate the manifest
   version, and retain its absolute path and project root. Top-level command help can enumerate
   entry-point metadata without importing implementations. Task discovery imports lightweight
   `isaaclab.tasks` registration modules; those modules and their package initializers must
   not import customer USD/Isaac Sim code or instantiate a factory.
2. **Declare factories and publish lightweight Lab task placeholders.** Each Arena or customer
   registration module calls the shared helper for its environments. Store the environment
   name, factory import string, owner, and Arena callback; keep these declarations separate
   from the loaded factory/config entries in `EnvironmentRegistry`. This must happen before
   Lab looks up `--task`, so project loading cannot depend on a callback that itself requires
   an undiscoverable task. A decorator imported only from the manifest's runtime
   `registration_modules` is insufficient for early discovery.
3. **Register components at the safe runtime stage.** After simulation startup and before any
   registry-backed configuration/spec decoding, load built-ins, the manifest's explicit
   `registration_modules`, then the factory/config types selected by the command or Experiment.
   Keep customer package `__init__.py` files free of eager registration. Preserve a single
   simulation startup across the Lab callback and training workflow.
4. **Build a project-scoped catalogue.** Check the requested names and construct the selected
   catalogue from the live registries. Pass that same selection into generation and graph-spec
   validation. Do not delete global built-ins to restrict the agent's vocabulary. Registrations
   internal to a Python factory can remain outside the editable graph catalogue.
5. **Build through the existing environment interfaces.** Evaluation decodes the typed
   Experiment and invokes the selected `ArenaEnvironmentFactory[Cfg]`. Training invokes the
   same factory, then `ArenaEnvBuilder.build_registered()` supplies Lab's final Gym
   configuration. Preserve project physics, reset events, predicates, and metrics in both paths.

The current `ensure_assets_registered()` flag tracks only built-in imports; it must not cause
a later project load to be skipped. Keep built-in and project-module registration state
separate, with guards against recursive imports. Repeated registration of the identical
implementation is idempotent; a different implementation under the same key is an error that
names both owners. Apply this to registry decorators and Gym placeholders, which currently
warn-and-skip or silently skip some collisions. Keep existing keys, including task class names;
choose unique customer names rather than silently overriding Arena components.

Use an explicit project context rather than inferring the project from the current directory
or whichever modules happen to have been imported. Initially allow one project context per
worker process; run different projects in separate workers so singleton registry state cannot
leak across projects. Missing project packages, registrations, and entry points should report
the missing name, selected runtime, and manifest path.

Omitting `--project` preserves built-in workflows and existing factory-only extensions that
do not require a project catalogue. A spec that references project-owned components without
loading that project must fail explicitly, not silently substitute built-in components.

## Target package, configuration, and commands

For an external package `acme_cell`, publish a lightweight registration module through Lab's
existing entry-point group:

```toml
[project.entry-points."isaaclab.tasks"]
acme_cell = "acme_cell.task_registration"
```

The module uses the proposed helper; its path and signature below are part of this design:

```python
# acme_cell/task_registration.py -- no simulation-dependent imports
from isaaclab_arena.environments.registration import register_arena_environment

register_arena_environment(
    name="acme_insertion",
    factory="acme_cell.environments:AcmeInsertionEnvironment",
)
```

The factory must declare `name = "acme_insertion"` and directly subclass
`ArenaEnvironmentFactory[AcmeInsertionCfg]`. The helper records a string; it does not load
that class or duplicate its configuration declaration. Runtime loading derives the config
type from the factory's existing generic base. Calling the helper again for the same name
and factory is idempotent; a different factory or an unrelated Gym registration under that
name is a conflict. Arena's built-in registration module uses the same helper.

Arena alone publishes the `arena` command under `isaaclab.cli`; customer packages need only
their `isaaclab.tasks` entry point. A project using Lab directly can keep its existing Gym
registration module, but an arbitrary Lab/Gym environment needs an explicit Arena adapter
before it can participate in Arena evaluation or graph authoring.

Use the external-project proposal's manifest schema, without adding competing factory
discovery fields:

```yaml
# /path/to/customer_project/project.yaml (proposed)
schema_version: 1
project: acme_cell
registration_modules: [acme_cell.registration]
catalogue:
  assets: [acme_fixture, acme_part, droid_differential_ik, light]
  tasks: [AcmeInsertionTask]
  relations: ["on", is_anchor, align_with]
```

`acme_cell.registration` imports the customer's asset, task, relation, and optional policy
definitions after simulation startup. It is distinct from `acme_cell.task_registration`,
which declares environment names and import strings during discovery. Registering the loaded
factory via `@register_environment` as well must be harmless when it refers to the identical
class. The manifest selects components and the authoring catalogue, not another discovery
mechanism for factories.

The existing typed Experiment structure can remain unchanged:

```yaml
# /path/to/customer_project/experiments/insertion.yaml
runs:
  insertion_smoke:
    environment:
      type: acme_insertion
      enable_cameras: false
    policy:
      type: zero_action
    rollout_limit:
      num_episodes: 1
```

After completing the supported native Arena setup, install the external distribution into
that runtime. The following target commands run from the Arena root:

```bash
uv pip install --python .venv/bin/python --no-deps --editable /path/to/customer_project

uv run isaaclab arena evaluate \
  --project /path/to/customer_project/project.yaml \
  --experiment-config /path/to/customer_project/experiments/insertion.yaml

# Requires the RL-capable factory and configuration described below.
uv run isaaclab train \
  --project /path/to/customer_project/project.yaml \
  --task acme_insertion --rl_library rsl_rl \
  --num_envs 16 --max_iterations 2
```

The `--no-deps` install assumes project-specific dependencies are already present; install
those explicitly without replacing Arena/Lab's pinned runtime dependencies. A later exact
environment sync can remove packages installed outside the runtime's dependency lock, so
repeat the example install afterward or maintain them in the customer's runtime dependency
configuration. Do not silently create another `.venv` under the example directory.

From the customer directory, explicitly select the prepared Arena uv project when needed:

```bash
uv run --no-sync --project "$ARENA_ROOT" isaaclab arena evaluate \
  --project "$CUSTOMER_ROOT/project.yaml" \
  --experiment-config "$CUSTOMER_ROOT/experiments/insertion.yaml"
```

Here the first `--project` belongs to **uv** and selects the runtime; the second belongs to
**Arena** and selects the registration/catalogue context. `uv` does not perform registration.
For Docker, install the customer package inside the selected Arena container and use its
supported launcher with container-visible manifest/resource paths. Installing only on the
host does not expose entry points inside the container. Codex stays on the host and invokes
that runtime through the existing skills; no second Codex login is needed in Docker.

## Training-specific requirements and argument ownership

For `isaaclab train`, the customer's factory must return an environment with suitable
observations, actions, rewards, resets, and termination behavior. It must supply both existing
RL configuration fields, for example:

```python
rl_framework_entry_point="rsl_rl_cfg_entry_point"
rl_policy_cfg="acme_cell.agents:InsertionRslRlCfg"
```

These are arguments to `IsaacLabArenaEnvironment`, not new `project.yaml` fields. A completion
predicate and an Arena `zero_action` or VLM evaluation policy do not establish RL support.
Replace the current placeholder's unconditional generic RSL-RL config with declared training
metadata or require explicit `--rl_library` until the selected factory's real configuration
is available. An evaluation-only factory should fail training with an actionable unsupported
training/configuration message before rollout; it should remain usable for evaluation.

Lab owns backend selection, trainer flags, and trainer Hydra overrides. Arena owns `--project`,
factory/builder configuration, and its variation arguments. Read the project option early
without importing project code; consume it in Arena's registration callback before remaining
arguments reach Lab/Hydra. Add it to Experiment Runner's parser for evaluation. No Lab parser
should need to understand the manifest schema. Preserve the project arguments when forwarding
to workers or selecting a backend, and retain explicit `--external_callback` compatibility.

Refactor the legacy callback adapter to construct the same typed environment configuration
used by Experiment Runner, rather than requiring every external factory to expose
`_legacy_argparse_cfg_type`. Keep an adapter for existing factories. Initial training support
is RSL-RL, where this branch already invokes the callback; other RL backends need equivalent
startup/config-registration integration and their own tests before being advertised.

## Workbench as the in-repository external-project example

A new repository is optional. Follow the linked proposal by moving the canonical Workbench
YAMLs and force recipes into
`examples/external_project/src/workbench_example/workbench_cleanup/`, and publishing the
separate `arena-workbench-example` distribution. Move the workbench, socket-set, and
oscilloscope asset registrations into `workbench_example/assets.py`, preserving their keys,
hosted USD URLs, physics, and affordances. Remove their original built-in registrations.
Reuse Arena's bin, tools, DROID, relations, and atomic tasks. Do not auto-install or auto-import
the example from Arena core.

The proposed move itself needs no new task implementation or RL reward design. Existing
graph authoring, preview, and force-control commands gain the shared `--project` option. To
demonstrate **named** `isaaclab arena evaluate` selection as well, add a thin typed factory
that loads the packaged Workbench graph through the existing spec/builder path. This is an
additional CLI demonstration beyond the relocation in the customer-project proposal. It
must not copy the scene, change the four-subtask order, or imply that Workbench is ready for
RL training. Use a separate small customer task/factory fixture to demonstrate `isaaclab train`.
Publish `workbench_example.task_registration` under `isaaclab.tasks` and declare this wrapper
with the shared helper. Discovery may expose its name once the package is installed, but its
asset implementations remain unloaded until runtime project registration.

Package YAML/JSONL resources so both wheel and editable installs work, preserving relative
scene includes. Resolve manifest-owned paths against the manifest and package resources
through the installed package; do not depend on the Arena checkout's current directory.
Update `workbench.rst` to install the example separately, start the authoring agent from its
root, supply its manifest to runtime commands, and retain the shared runtime/Codex setup
includes. Update the authoring/runtime skills to distinguish customer root, Arena source root,
runtime path mapping, and artifact directory. Hosted USDs and existing documentation media
can remain in their current locations.

## Required refactors and validation

| Area | Modification |
| --- | --- |
| Core registration | Add the shared `register_arena_environment` declaration helper, project loader, and explicit context. Store lazy declarations separately from loaded factory/config registrations. Centralize loading outside `isaaclab_arena_environments.cli`, retaining that module as a compatibility adapter. Track ownership and enforce consistent duplicate handling. |
| `environment_discovery.py` and `isaaclab_task_registration.py` | Replace scanning the separate Arena environment entry-point group with Lab's `load_external_tasks()`. Both built-in and customer modules declare environments through the helper. Migrate package examples and discovery tests to module entry points; defer factory imports. |
| `isaaclab_interop.py` | Load the selected project before factory/config lookup, consume project arguments, replace only Arena-owned placeholders, and register the customer's final RL metadata. Use the typed construction path. |
| Experiment/config loading | Discover the same `isaaclab.tasks` modules as Lab, then load project components and selected Arena factory/config types before `_registered_environment_cfg_types()` and policy-type resolution. Ordinary Gym-only registrations are not Arena selectors. Retain project context through each Run; do not let a prior built-in registration flag bypass it. |
| Authoring/spec/object-control tools | Share `--project`, selected catalogues, safe import order, and definition/reload checks. Include Workbench's `PressButtonTask`, clutter/position-limit relations, lights, and HDR handling beyond the current catalogue defaults. |
| Lab integration | Keep Lab unaware of the Arena manifest schema. Verify callback timing and argument forwarding for supported workflows; extend the generic registration hook to other backends only with coverage. Preserve startup settings such as cameras before simulation launch. |
| Workers and artifacts | Install the same external distribution in subprocesses, distributed ranks, and remote workers. Pass the manifest and runtime-valid paths; save the resolved catalogue, package versions, Arena/Lab revisions, asset IDs, and effective configuration with outputs. |

Keep project context in the saved run/spec metadata so a fresh process can reload it. The
initial CLI selection is explicit; a saved manifest reference must be relocatable or supplied
again at launch, not an unportable host-only absolute path. Project module imports execute
customer code; catalogue selection defines the authoring vocabulary, not a security sandbox.

Acceptance checks should cover:

1. **Import isolation:** help and task-name discovery do not import customer simulation
   modules. Conflicting registrations fail with both owners; repeated identical loads succeed.
   A single package entry point can declare multiple environments, and both commands discover
   the same names. Existing Lab-only modules still work without being treated as Arena factories.
2. **Catalogue and reload:** custom assets/tasks/relations appear in the actual selected
   catalogue, and saved graph/factory configurations reload in a fresh process. Missing
   project packages, unknown names, bad constructor parameters, and invalid prim references
   produce specific errors.
3. **Execution:** short evaluation and RSL-RL training of an RL-capable external fixture,
   including build/reset and a small parallel batch. Confirm custom rewards, success/failure
   predicates, metrics, and configured physics survive both paths. Check that an
   evaluation-only factory is rejected clearly by training.
4. **Workbench parity:** preserve the migrated scene, asset settings, four-subtask order,
   1,000-step zero-action preview, and successful force recipe. Check required prims in the
   spawned stage as well as source USD. This does not establish robot-policy success.
5. **Installation and transport:** repeat with an editable install and a wheel, from a project
   copied outside Arena, without `PYTHONPATH` injection. Test native and Docker setups and a
   fresh worker. The moved asset registrations must be absent before the example is loaded.

Report catalogue membership, definition/reload validity, USD references, build/reset, policy
contracts, task/metric checks, and observed rollout success separately, as in the linked
proposal. Mark unexecuted stages `not_run` or `skipped`; registration and successful stepping
alone do not guarantee reachability, task solvability, or policy compatibility.

## Remaining implementation work

1. **A released Lab dependency contract.** Automatic task callback discovery requires the pinned Lab change.
   Document or check the required capability/version; installing Arena into an older Lab
   environment will not enable these hooks automatically.
2. **Broader workflow coverage.** Automatic registration currently covers RSL-RL train/play and
   demo record/replay. `teleop run`, zero/random agents, other RL backends, and export paths do
   not call the new registration helper. Either extend coverage or clearly document the
   supported subset.
3. **Consistent configuration forwarding.** The Lab interop path still uses the legacy argparse
   adapter. It supports registered variation overrides but does not forward builder overrides
   or recorded-variation replay configuration completely.
4. **Installation and end-to-end validation.** Add fresh-install tests using real package
   metadata, an external environment package, and execution outside the repository directory.
   Verify a short evaluation, training run, and recording/replay cycle. Earlier implementation
   validation reported 17 passing focused tests; it does not establish these full workflows.
5. **A cleaner callback contract as follow-up.** Registration currently temporarily replaces
   `sys.argv` and calls a zero-argument callback. Prefer an explicit `callback(argv)` interface,
   retaining an adapter for existing callbacks. This would make argument ownership clearer and
   testing simpler.
6. **Unified discovery implementation.** Replace the branch-specific environment entry-point
   loader with the shared declaration helper and `isaaclab.tasks` module discovery described
   above. Update the registration examples, typed configuration loading, and discovery tests
   together; changing only the entry-point group name would leave incompatible module/class
   loading contracts.
