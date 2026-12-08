# DarshanFlow

![DarshanFlow](figs/darshan-flow.png)

A command-line tool for running Machine Learning I/O experiments with
[Darshan](https://www.mcs.anl.gov/research/projects/darshan/) instrumentation,
either locally or on Slurm, and then analyzing the results.

Everything is built around a **campaign**: a directory holding one experiment
description (`campaign.yaml`) plus everything produced from it (launchers, runs,
logs, metrics). The tool has no global state. A campaign is just a folder.


![DarshanFlowArch](figs/darshanflow-arch.jpg)

## Contents

- [Layout](#layout)
- [Requirements](#requirements)
- [Quick start](#quick-start)
- [Resulting campaign structure](#resulting-campaign-structure)
- [Key rules](#key-rules)
- [Current limitations and Future work (schema v1)](#current-limitations-and-future-work-schema-v1)
- [End-to-end example](#end-to-end-example)
  - [1. Initialize the campaign](#1-initialize-the-campaign)
  - [2. Add the workload and dataset](#2-add-the-workload-and-dataset)
  - [3. Configure the experiment](#3-configure-the-experiment)
    - [Workload and dataset](#workload-and-dataset)
    - [Experiment arguments and sweep](#experiment-arguments-and-sweep)
    - [Execution environment](#execution-environment)
    - [Darshan instrumentation](#darshan-instrumentation)
    - [Execution backend](#execution-backend)
    - [Post-experiment analysis](#post-experiment-analysis)
  - [4. Build the campaign](#4-build-the-campaign)
  - [5. Inspect execution with `--dry-run`](#5-inspect-execution-with---dry-run)
  - [6. Submit the experiment](#6-submit-the-experiment)
  - [7. Analyze the completed run](#7-analyze-the-completed-run)
- [Troubleshooting](#troubleshooting)
  - [PyDarshan and `libdarshan-util` version mismatch](#pydarshan-and-libdarshan-util-version-mismatch)
  - [`run` cannot find a build, or the build became stale](#run-cannot-find-a-build-or-the-build-became-stale)
  - [The Slurm job was submitted, but the run is incomplete](#the-slurm-job-was-submitted-but-the-run-is-incomplete)
  - [The workload ran, but no Darshan logs were produced](#the-workload-ran-but-no-darshan-logs-were-produced)
  - [Darshan logs exist, but expected records are missing](#darshan-logs-exist-but-expected-records-are-missing)
  - [More `.darshan` files than expected](#more-darshan-files-than-expected)
  - [Metrics or plots requested from the CLI are missing](#metrics-or-plots-requested-from-the-cli-are-missing)
  - [The launcher reports success even though the workload failed](#the-launcher-reports-success-even-though-the-workload-failed)

## Layout

| Path            | What it is                                                           |
|-----------------|----------------------------------------------------------------------|
| `cli.py`        | Entry point. Parses arguments and dispatches to the package.         |
| `darshanflow/`  | Lifecycle stages: campaign, config, builder, runner, analysis. See [darshanflow/README.md](darshanflow/README.md). |
| `darshanflow/post/` | Post-processing: log simplification and the five metrics. See [darshanflow/post/README.md](darshanflow/post/README.md). |
| `schema1.yaml`  | Annotated reference example of the schema-v1 `campaign.yaml`.         |

## Requirements

### Core DarshanFlow dependencies
- Python 3.10+.
- PyYAML==6.0.3
- darshan==3.5.0
- matplotlib==3.11.1
- numpy==2.5.2
- pandas==3.0.5

Install them with
```
python -m pip install -r requirements.txt
```

### Format-specific dependencies
- h5py==3.16.0
- pyROOT==6.40.00

These dependencies are only required when working with the corresponding data formats.
**Note for pyROOT**: when importing ROOT, always import before numpy to avoid compatibility problems while ROOT is being imported.

### Environment
DarshanFlow was developed and tested on an HPC system using:
- Darshan/libdarshan-util 3.5.0
- Slurm 25.11.8

Slurm is only used for the Slurm execution backend. Local execution does not require Slurm.


## Quick start

```bash
# 1. Create a campaign (directories, starter campaign.yaml, manifest)
python3 cli.py init my-campaign

# 2. Put your workload and data in place, then edit my-campaign/campaign.yaml
#    (script, dataset, experiment args, sweep, darshan.library, slurm account...)
cp train.py   my-campaign/scripts/
cp data.h5    my-campaign/data/

# 3. Validate the config and generate launchers
python3 cli.py build my-campaign                  # every enabled target
python3 cli.py build my-campaign --target local   # only one target

# 4. Execute
python3 cli.py run my-campaign --target local --dry-run   # show what would run
python3 cli.py run my-campaign --target local             # runs now and streams output
python3 cli.py run my-campaign --target slurm             # sbatch submission only

# 5. Analyze a finished run
python3 cli.py analyze my-campaign                        # latest run, metrics/graphs set in its config
python3 cli.py analyze my-campaign --run hdf5_20260922_101500 --metrics io bandwidth --graphs none
```

`CAMPAIGN` defaults to the current directory for `build`, `run` and `analyze`.
Errors are reported as `error: ...` with exit code 1 and no traceback.

## Resulting campaign structure

```
my-campaign/
├── campaign.yaml                  # the only file you edit
├── .darshanflow/manifest.json     # marks the directory as a campaign
├── data/  scripts/
├── launchers/build-<YYYYMMDD_HHMMSS>-<ID>/          # one bundle per exact campaign.yaml content
│   ├── campaign.yaml              # byte-for-byte snapshot
│   ├── local.sh  slurm.sh
│   └── darshan_env.conf           # only in generated mode
└── runs/<format>_<YYYYMMDD_HHMMSS>/
    ├── config.yaml  launcher.sh   # provenance copied by the launcher
    ├── darshan_env.conf
    ├── logs/<case>.txt            # workload stdout/stderr
    ├── darshan_logs/<case>/        # raw *.darshan, only when enabled
    ├── timings/<case>.txt          # GNU time, for every case
    ├── timings/<case>.execution.txt # backend, hostname and Slurm identifiers
    └── analysis/<case>/           # created by `analyze`, rebuilt on every run
```

A **case** is a single invocation of the workload: `workers_<N>` for each
`sweep.num_workers` value, or `run` when there is no sweep.

## Key rules

- **Any change to `campaign.yaml`, even a comment, requires a new `build`.**
  `run` only dispatches the bundle whose ID matches the current file bytes.
- Bundles and runs are never deleted or reused. They are the provenance record.
- `analyze` reads the run's `config.yaml` snapshot, not the live
  `campaign.yaml`. CLI flags can only narrow what that snapshot enables.

## Current limitations and Future work (schema v1)

Several limits are deliberate at this stage of development, and still in development for Darshanflow later iterations:

- **Ignored on purpose:**
  - `darshan.config.rank_include` / `rank_exclude` are validated but never
    written to `darshan_env.conf`. That file only keeps a commented example.
  - `campaign.name` is validated but only informational. It is not used in
    paths or IDs.
  - `dataset.format` only selects the run ID prefix (`WORKFLOW`). It is not
    passed to the workload or used by the analysis.
  - `environment.sanity_imports` is diagnostic only. It prints module locations
    and changes nothing.
- `workload.type` supports only `python`. The workload runs as
  `python3 <script> --data-path <dataset> [experiment flags] [--num-workers N]`.
- `sweep` supports only `num_workers`.
- Slurm: every case runs as one `srun --ntasks=1` task. `nodes` only feeds
  `#SBATCH`, and there is no MPI or multi-rank execution.
- `run --target slurm` submits the job but does not track it. Run `analyze`
  only after the job has finished. Incomplete runs are rejected.
- `.darshanflow/manifest.json` is written once by `init` and never updated.
- `analyze` handles one run at a time. There is no comparison across runs.



---

## End-to-end example

The following example shows a complete HDF5 campaign running on a Slurm system.


### 1. Initialize the campaign

Create a new campaign with:

```bash
python cli.py init campaign
```

DarshanFlow creates the campaign directory and its initial structure.


The initial campaign contains the configuration file and directories for the
dataset, workload, generated launchers, and experiment runs.

```text
campaign/
├── campaign.yaml
├── data/
├── launchers/
├── runs/
└── scripts/
```

### 2. Add the workload and dataset

Place the training program under `scripts/` and the input dataset under `data/`.

For this example:

```text
campaign/
├── campaign.yaml
├── data/
│   └── mc_normalized_rntuple_10M.h5
├── launchers/
├── runs/
└── scripts/
    └── hdf5_tr.py
```

The campaign is now self-contained: its configuration refers to files relative
to this directory.

### 3. Configure the experiment

The campaign is defined in `campaign.yaml`. The file describes the workload,
dataset, experiment parameters, execution environment, Darshan instrumentation,
execution backend, and post-processing settings.

#### Workload and dataset

The workload section identifies the program that DarshanFlow will execute, while
the dataset section specifies its input data.

```yaml
workload:
  type: python
  script: scripts/hdf5_tr.py

dataset:
  format: hdf5
  path: data/mc_normalized_rntuple_10M.h5
```

In this campaign, `hdf5_tr.py` is the training workload and
`mc_normalized_rntuple_10M.h5` is the HDF5 dataset passed to it.

#### Experiment arguments and sweep

Arguments that remain fixed across all cases are declared under `experiment`:

```yaml
experiment:
  strategy: eager
  model: M2
  batch_size: 64
  epochs: 1
  log_every: 50000
  persistent_workers: true
```

DarshanFlow translates these entries into command-line arguments for the
workload.

Parameters that vary between cases are declared separately under `sweep`:

```yaml
sweep:
  num_workers:
    - 32
```

This configuration contains one case, `workers_32`. A larger list would produce
one case for each worker count.


#### Execution environment

The `environment` section describes the runtime environment required by the
workload:

```yaml
environment:

  venv: /pscratch/sd/s/satt/sprints/myvenv

  variables:
    OMP_NUM_THREADS: 4
    MKL_NUM_THREADS: 4
    OPENBLAS_NUM_THREADS: 4
    NUMEXPR_NUM_THREADS: 4

  setup:
    local: []

    slurm:
      - 'export ATLAS_LOCAL_ROOT_BASE=/cvmfs/atlas.cern.ch/repo/ATLASLocalRootBase'
      - 'source ${ATLAS_LOCAL_ROOT_BASE}/user/atlasLocalSetup.sh'
      - 'lsetup prmon'
      - 'asetup Athena,main--dev3LCG,latest'

  sanity_imports:
    - torch
    - h5py
```

`venv` selects the Python virtual environment. `variables` defines environment
variables exported before the workload starts, while `setup.slurm` contains
site-specific shell commands executed on Slurm systems.

`sanity_imports` is diagnostic: DarshanFlow imports the listed Python modules
and prints their resolved locations before running the experiment. These imports
are outside the timed workload; leave the list empty for overhead benchmarks
where warming caches or loading libraries beforehand is undesirable.


#### Darshan instrumentation

Darshan instrumentation is configured directly in the campaign:

```yaml
darshan:
  enabled: true

  library: /path/to/darshan/lib/libdarshan.so

  nonmpi: true
  dxt: true

  config:
    mode: generated
    path: darshan_env.conf
```

`library` must point to the Darshan runtime library available on the target
system. With `nonmpi: true`, DarshanFlow enables instrumentation for non-MPI
applications, and `dxt: true` enables DXT tracing.

When `config.mode` is `generated`, DarshanFlow creates `darshan_env.conf` from
the remaining configuration entries. The generated file explicitly enables or
disables `DXT_POSIX` and `DXT_MPIIO` according to `dxt`. In external mode the
user remains responsible for the contents of the external configuration,
including its DXT directives.

To run without Darshan, use:

```yaml
darshan:
  enabled: false
```

The launcher clears inherited `DARSHAN_*` and `DXT_*` variables and removes
conventional `libdarshan*.so*` entries (including filesystem symlinks to them)
from `LD_PRELOAD` before setup and again after setup, before sanity imports.
Other preload libraries are preserved. Runtime overrides should be specified
through the campaign's Darshan settings or its configuration file, not inherited
from the site environment. When enabled, Darshan's environment and library are
passed only to the workload via `env`, not to `srun`, GNU time or `tee`.
The disabled configuration needs no Darshan library or configuration file.

This isolates normal dynamic preloading, not instrumentation that is already
linked into a binary or injected independently by the site (e.g. a loader
configuration or scheduler plugin). Nonstandard library aliases that cannot be
resolved as filesystem paths are not recognized. A launcher started with Darshan
already loaded cannot unload its own mapping. Validate the workload's loaded
libraries on the execution node before using results as an uninstrumented baseline.

Record limits can be configured per module:

```yaml
config:
  max_records:
    POSIX: 5000
    DXT_POSIX: 325520
```

File paths can be excluded from instrumentation using regular expressions:

```yaml
  name_exclude:
    - '\.pyc$'
    - '^/cvmfs'
    - '^/lib64'
    - '^/lib'
    - '^/gpfs/'
    - '^/work2'
    - '^/tmp'
    - '^/dev'
    - '^/scratch1'

  name_include: []
```

The campaign can similarly restrict which applications are instrumented:

```yaml
  app_exclude:
    - git
    - ls
    - sh
    - hostname
    - sed
    - g++
    - date
    - cc1plus
    - cat
    - which
    - tar
    - ld
    - prmon
    - uname
    - ps
    - rm
    - tee
    - srun

  app_include:
    - python
```

Here, Python processes are explicitly included while common shell and utility
programs are excluded, preventing unrelated operations from producing Darshan
logs.

Additional runtime settings are also exposed:

```yaml
  modmem: 100

  rank_exclude: []
  rank_include: []

  dxt_small_io_trigger: 0.01

  dump_config: false
```

`modmem` controls Darshan module memory allocation, while
`dxt_small_io_trigger` configures the threshold used by DXT for retaining
small-I/O traces.

`rank_include` and `rank_exclude` are part of the schema but are not emitted
into generated Darshan configuration files in schema v1.

#### Execution backend

The campaign can define both local and Slurm execution, with each backend
independently enabled or disabled.

```yaml
execution:

  local:
    enabled: false

  slurm:
    enabled: true

    nodes: 1
    cpus_per_task: 256
    time: "12:00:00"

    constraint: cpu
    qos: regular
    account: m2845
```

For this campaign, local execution is disabled and Slurm is enabled.
DarshanFlow translates these values into the corresponding `#SBATCH`
directives when generating the Slurm launcher.

#### Workload timing

Every case is measured using GNU `/usr/bin/time` on the execution host, inside
`srun` for Slurm and outside the instrumented environment. GNU time is required
on the execution host even when Darshan is disabled. No additional YAML keys
are needed. The measured interval includes process startup, execution, exit
and any Darshan finalization performed before the process exits. Setup commands,
sanity imports, queue time and job-step startup are not part of that interval.

`timings/<case>.txt` contains key-value records:

```text
elapsed_s=244.73
user_s=238.12
system_s=3.82
max_rss_kb=1843200
exit_code=0
```

The numbers are illustrative. GNU time normally reports elapsed time in
hundredths of a second; `max_rss_kb` is not the simultaneous memory sum of all
workers. A failed or killed command may produce additional diagnostic lines or
an incomplete timing file. The launcher's existing exit-status policy is
unchanged; inspect the workload log, timing record and scheduler status.

`timings/<case>.execution.txt` contains the backend, job ID, step ID and hostname.
The Slurm identifiers are captured inside the task, and are empty if unavailable.
After job completion they can be used to recover scheduler accounting, for example:

```bash
sacct -j JOB_ID --format=JobIDRaw,State,ElapsedRaw,Start,End,AllocCPUS,TotalCPU,MaxRSS,ExitCode --parsable2
```

Application-specific timestamps remain in `logs/<case>.txt`. Darshan runtime
and I/O metrics remain in the raw logs when instrumentation is enabled. These
are distinct measurement boundaries; the Darshan runtime is not a substitute
for the common external elapsed time. Cross-run comparisons, phase extraction
and repetitions remain external to DarshanFlow.

Launcher tests (Linux, Bash, GNU time, gcc and PyYAML):

```bash
python3 -m unittest discover -s tests -v
```

The tests use a dynamically loaded probe library and simulated Slurm, not the
actual Darshan runtime or a production Slurm cluster.

#### Post-experiment analysis

The final section specifies which analyses should run after the experiment:

```yaml
analysis:

  metrics:

    io:
      enabled: true

    access:
      enabled: true

    metadata:
      enabled: true

    bandwidth:
      enabled: true

    balance:
      enabled: true

  graphs:

    compact:
      enabled: true

    individual:
      enabled: false
```

The five metric families are enabled here, together with compact graph
generation. Individual per-metric graphs remain disabled.

These settings are stored with the run and later used by `analyze`, so analysis
is tied to the same configuration snapshot that produced the experiment.


### 4. Build the campaign

Before execution, the campaign must be built:

```bash
python cli.py build campaign/ --target slurm
```

A build validates the configuration and creates a launcher bundle:

```text
campaign/
└── launchers/
    └── build-20260915_064900-c15473fc79e1/
        ├── campaign.yaml
        ├── darshan_env.conf
        └── slurm.sh
```



The build ID is derived from the exact `campaign.yaml` contents, the
DarshanFlow version and the builder format version. The timestamp records the
first creation of that bundle in local time, using the same format as run IDs.
Rebuilding an identical configuration reuses its bundle and timestamp, even
when building an additional target. `run` resolves the matching hash, not the
newest timestamp. Bundles from earlier builder versions are preserved but
require a new `build` before dispatch through the updated CLI. The `# Build:`
header in each run's copied `launcher.sh` identifies its originating bundle.

The generated Slurm launcher contains the requested scheduler configuration,
environment setup, virtual environment activation, workload invocation, and
Darshan environment.


When `darshan.config.mode: generated` is used, DarshanFlow also produces the
corresponding `darshan_env.conf`.



The generated file translates the relevant YAML options into Darshan runtime
configuration such as DXT modules, record limits, path filters, application
filters, and DXT small-I/O settings.

### 5. Inspect execution with `--dry-run`

Before submitting the job, the exact launcher can be checked without executing
anything:

```bash
python3 ../cli.py run . --target slurm --dry-run
```


DarshanFlow resolves the build corresponding to the current campaign and shows
the command that would be executed.

### 6. Submit the experiment

Submit the campaign with:

```bash
python3 ../cli.py run . --target slurm
```

For Slurm, `run` performs the submission and reports the resulting batch job ID.
It does not wait for or track job completion.

Each sweep value becomes a **case**. A case is one invocation of the workload
and is named:

```text
workers_<N>
```

If no worker sweep is configured, the case is named:

```text
run
```

During execution, raw Darshan logs are stored separately for each case.

Multiple `.darshan` files may be produced for one case because the parent Python
process and DataLoader worker processes are instrumented independently.

### 7. Analyze the completed run

After the Slurm job has finished, analyze the run with:

```bash
python3 cli.py analyze campaign --run latest --metrics all --graphs all
```

The analysis stage:

1. discovers the Darshan logs belonging to each case;
2. converts them to JSON;
3. applies the configured inclusion and exclusion filters;
4. produces a normalized `simplified.json`;
5. computes the selected metrics;
6. generates the requested graphs.

The simplification stage also identifies parent and worker processes and reports
how many records from each log were retained.



A completed run keeps execution provenance, raw logs, workload output, and
analysis results together:


For each case, analysis output is separated by metric:

```text
analysis/workers_32/
├── access/
├── balance/
├── bandwidth/
├── checks/
├── io/
├── json/
├── metadata/
└── simplified.json
```

At completion, DarshanFlow reports the number of successful and failed cases and
the location of the generated analysis. 

Here is the status of the directory of the described example at the end of the loop:

```
.
├── campaign.yaml
├── data
│   └── mc_normalized_rntuple_10M.h5
├── launchers
│   └── build-20260915_064900-c15473fc79e1
│       ├── campaign.yaml
│       ├── darshan_env.conf
│       └── slurm.sh
├── runs
│   └── hdf5_20260915_065425
│       ├── analysis
│       │   └── workers_32
│       │       ├── access
│       │       ├── balance
│       │       ├── bandwidth
│       │       ├── checks
│       │       ├── io
│       │       ├── json
│       │       ├── metadata
│       │       └── simplified.json
│       ├── config.yaml
│       ├── darshan_env.conf
│       ├── darshan_logs
│       │   └── workers_32
│       │       ├── satt_python3_id617945-617945_9-15-24866-2506234444189183387_1.darshan
│       │       ├── satt_python3_id617945-617987_9-15-24905-3046823732300316721_1.darshan
│       │       ├── satt_python3_id617945-617988_9-15-24905-1100529832424311032_1.darshan
│       │       ├── satt_python3_id617945-617989_9-15-24905-6383561448811509936_1.darshan
│       │       ├── satt_python3_id617945-617990_9-15-24905-12692896219747443793_1.darshan
│       │       ├── satt_python3_id617945-617994_9-15-24905-3827131302455158497_1.darshan
│       │       ├── satt_python3_id617945-618001_9-15-24905-10770682974994527273_1.darshan
│       │       ├── satt_python3_id617945-618005_9-15-24905-771956025853291629_1.darshan
│       │       ├── satt_python3_id617945-618009_9-15-24905-3531488561374975918_1.darshan
│       │       ├── satt_python3_id617945-618011_9-15-24905-328233731623498846_1.darshan
│       │       ├── satt_python3_id617945-618017_9-15-24905-2285935353007855580_1.darshan
│       │       ├── satt_python3_id617945-618021_9-15-24905-14346789489200826010_1.darshan
│       │       ├── satt_python3_id617945-618022_9-15-24905-18418135780413664249_1.darshan
│       │       ├── satt_python3_id617945-618029_9-15-24905-1369835230426482146_1.darshan
│       │       ├── satt_python3_id617945-618033_9-15-24905-17561631238595779110_1.darshan
│       │       ├── satt_python3_id617945-618043_9-15-24905-12444804990626427368_1.darshan
│       │       ├── satt_python3_id617945-618044_9-15-24905-114989376377877904_1.darshan
│       │       ├── satt_python3_id617945-618045_9-15-24905-1323152218421639392_1.darshan
│       │       ├── satt_python3_id617945-618046_9-15-24905-14479903959341955132_1.darshan
│       │       ├── satt_python3_id617945-618050_9-15-24905-1973313031553978351_1.darshan
│       │       ├── satt_python3_id617945-618054_9-15-24905-16533675712158925830_1.darshan
│       │       ├── satt_python3_id617945-618061_9-15-24905-1951179669484806285_1.darshan
│       │       ├── satt_python3_id617945-618065_9-15-24905-11290778605296909480_1.darshan
│       │       ├── satt_python3_id617945-618069_9-15-24905-17875813961669516666_1.darshan
│       │       ├── satt_python3_id617945-618070_9-15-24905-2071622064161494699_1.darshan
│       │       ├── satt_python3_id617945-618071_9-15-24905-12872001856937029126_1.darshan
│       │       ├── satt_python3_id617945-618075_9-15-24905-17123275490509761263_1.darshan
│       │       ├── satt_python3_id617945-618085_9-15-24905-13471220073783699163_1.darshan
│       │       ├── satt_python3_id617945-618089_9-15-24905-13200812842805839855_1.darshan
│       │       ├── satt_python3_id617945-618093_9-15-24905-12824762917278199173_1.darshan
│       │       ├── satt_python3_id617945-618097_9-15-24905-12650942678705449884_1.darshan
│       │       ├── satt_python3_id617945-618107_9-15-24906-12872001856937029126_1.darshan
│       │       └── satt_python3_id617945-618108_9-15-24906-9223209897891232820_1.darshan
│       ├── launcher.sh
│       └── logs
│           └── workers_32.txt
├── scripts
│   └── hdf5_tr.py
├── slurm-58358130.out
└── slurm-58358409.out

18 directories, 46 files
```


## Running a campaign locally

Local execution runs each case with `python3` through a Bash launcher, without
Slurm, `sbatch`, or `srun`. Run the commands below from the repository root.

### Prepare the local environment

Install the Python dependencies listed under [Requirements](#requirements):

```bash
python3 -m pip install -r requirements.txt
```

You need Bash, a separately installed Darshan runtime (`libdarshan.so`) with
non-MPI support, and your workload's dependencies, such as `torch` and `h5py`.
The Python requirements do not install the runtime. Analysis requires
`darshan-parser` on `PATH` and PyDarshan with a compatible `libdarshan-util`;
see [version-mismatch troubleshooting](#pydarshan-and-libdarshan-util-version-mismatch).

### Create and configure a local campaign

```bash
python3 cli.py init local-campaign
cp /path/to/hdf5_tr.py local-campaign/scripts/
cp /path/to/dataset.h5 local-campaign/data/
```

Supply your own script and dataset; neither is included in the repository.
The script must accept `--data-path` and, for worker sweeps, `--num-workers`.
In `local-campaign/campaign.yaml`, replace the sections below and keep the
remaining starter settings, including the complete Darshan configuration and
analysis toggles. Relative paths resolve against the campaign directory.

```yaml
workload:
  type: python
  script: scripts/hdf5_tr.py

dataset:
  format: hdf5
  path: data/dataset.h5

execution:
  local:
    enabled: true
  slurm:
    enabled: false

experiment:
  strategy: eager
  model: M2
  batch_size: 16
  epochs: 1
  log_every: 500
  persistent_workers: true

sweep:
  num_workers: [1, 2]
```

With Slurm disabled, its resource and account settings are unnecessary.
Local runs use available resources without reserving CPUs or enforcing Slurm
wall-time limits. Keep only experiment arguments your script accepts:
`batch_size` becomes `--batch-size`, and `true` passes a bare flag. This sweep
runs `workers_1` followed by `workers_2`. Remove `sweep` to run once without
`--num-workers`.

```yaml
environment:
  venv: null
  variables:
    OMP_NUM_THREADS: 1
    MKL_NUM_THREADS: 1
    OPENBLAS_NUM_THREADS: 1
    NUMEXPR_NUM_THREADS: 1
  setup:
    local: []
    slurm: []
  sanity_imports: [torch, h5py]
```

`venv: null` uses the inherited `python3`. To activate a virtual environment,
set `venv` to its directory using an absolute or campaign-relative path, and
install the workload dependencies there. Commands in `setup.local` run before
venv activation, variable exports, and diagnostic imports. Adjust
`sanity_imports` to your workload.

In `darshan`, keep `enabled: true` and `nonmpi: true`, set `library` to your
local runtime path, and keep the complete generated `config` block. Use
`dxt: true` for DXT tracing. Check `config.name_exclude`: the starter filters
exclude `/tmp` and several cluster paths. Remove exclusions matching your
dataset before building.

### Build and launch locally

```bash
python3 cli.py build local-campaign --target local
python3 cli.py run local-campaign --target local --dry-run
python3 cli.py run local-campaign --target local
```

The build validates the configuration and creates
`launchers/build-<YYYYMMDD_HHMMSS>-<ID>/local.sh`, a configuration snapshot, and
`darshan_env.conf` in generated mode. Rebuild after any `campaign.yaml` change,
including comments. `--dry-run` checks the matching bundle and prints its Bash
command; it does not run setup, check script or dataset existence, or test
Darshan loading. Execution streams output and waits for the launcher to finish.

### Inspect and analyze the local run

The launcher prints the run ID and output directory. For this sweep, the run
contains these files and directories (`analysis/` is created by `analyze`):

```text
local-campaign/runs/hdf5_<YYYYMMDD_HHMMSS>/
├── config.yaml  launcher.sh  darshan_env.conf
├── logs/workers_1.txt  logs/workers_2.txt
├── darshan_logs/workers_1/  darshan_logs/workers_2/
├── timings/workers_1.txt  timings/workers_2.txt
├── timings/workers_1.execution.txt  timings/workers_2.execution.txt
└── analysis/workers_1/  analysis/workers_2/
```

Check workload output and the `.darshan` files for each case before analysis.
A successful launcher status can hide workload errors; see
[launcher-status troubleshooting](#the-launcher-reports-success-even-though-the-workload-failed).
Activate your analysis environment first: `analyze` uses its calling environment
and does not activate the campaign's `environment.venv`.

```bash
python3 cli.py analyze local-campaign --run latest
# Alternatively, compute enabled metrics without plots:
python3 cli.py analyze local-campaign --run latest --graphs none
```

The run's `config.yaml` snapshot selects metrics and graphs. For a workload-only
check, set `darshan.enabled: false`, rebuild, and run locally; this produces
workload output and timing records but no Darshan logs and cannot be processed
by `analyze`.

## Standalone analysis and post-processing

Use `darshanflow/post/` directly to process logs from another launcher or
recompute metrics from JSON. No campaign directory, YAML, manifest, or
`init` / `build` / `run` steps are needed. `cli.py analyze` still requires a
campaign and a run configuration snapshot. Run these examples from the
repository root; outputs go under `manual-analysis/`.

### Choose the input stage

| Input | Start at |
|-------|----------|
| Raw `*.darshan` logs | Completeness check and JSON conversion |
| Exported `*.darshan.json` | Simplification and POSIX filtering |
| `simplified.json` from `simplify_logs.py` | Metric modules |

Raw conversion requires PyDarshan and a compatible `libdarshan-util`;
completeness checks require `darshan-parser` on `PATH`. JSON simplification
and CSV metrics use Python's standard library. Graphs require Matplotlib.
See [Requirements](#requirements) for installation and compatibility.

Keep each workload invocation's parent and worker logs together, with separate
input and output directories for different cases. Preserve original filenames:
the simplifier uses `_id<PPID>-<PID>_` and job metadata to group processes and
identify workers.

### Check and convert existing Darshan logs

Set `LOG_DIR` to the raw-log directory for one case:

```bash
LOG_DIR=/absolute/path/to/one-case-logs
mkdir -p manual-analysis/checks manual-analysis/json

for log in "$LOG_DIR"/*.darshan; do
    [ -f "$log" ] || continue
    darshan-parser --show-incomplete "$log" \
        > "manual-analysis/checks/$(basename "$log").txt"
done
```

Confirm that logs were found and review parser errors and reports.
`module contains incomplete data` indicates incomplete instrumentation;
this loop reports it without automatically rejecting the logs. Convert the
usable logs:

```bash
for log in "$LOG_DIR"/*.darshan; do
    [ -f "$log" ] || continue
    python3 -m darshan to_json "$log" \
        > "manual-analysis/json/$(basename "$log").json"
done
```

Verify each conversion: failures can leave empty or partial JSON. The original
basenames produce the `*.darshan.json` pattern required by the simplifier;
raw files are unchanged.

### Simplify and filter the JSON logs

```bash
mkdir -p manual-analysis
python3 -m darshanflow.post.simplify_logs manual-analysis/json \
    --include 'dataset\.h5$' \
    --output manual-analysis/simplified.json
```

For existing JSON, skip the raw-log steps and replace `manual-analysis/json`
with its directory. The simplifier searches recursively for `*.darshan.json`.
`--include` matches recorded file paths; change the regex to match your dataset,
or omit it to keep all POSIX records. `--exclude '__pycache__'` removes matches
after inclusion.

Check the summary for expected logs and retained records. Unreadable logs or
empty filter matches produce warnings but may still yield an output.
`simplified.json` contains named POSIX counters, process roles, and experiment
arguments from the recorded workload command line.

### Run selected metrics and graphs

Run any subset of these commands:

```bash
python3 -m darshanflow.post.io_intensity manual-analysis/simplified.json \
    --outdir manual-analysis/io
python3 -m darshanflow.post.access_pattern manual-analysis/simplified.json \
    --outdir manual-analysis/access
python3 -m darshanflow.post.metadata_pressure manual-analysis/simplified.json \
    --outdir manual-analysis/metadata
python3 -m darshanflow.post.effective_read manual-analysis/simplified.json \
    --outdir manual-analysis/bandwidth
python3 -m darshanflow.post.worker_balance manual-analysis/simplified.json \
    --outdir manual-analysis/balance
```

Plots are off by default. The first four modules write `file_metrics.csv`,
`proc_metrics.csv`, and `run_metrics.csv`. `worker_balance` writes process and
run CSVs, computing balance from workers and retaining parent rows for context.

All modules except `io_intensity` accept `--compact-graphs true` and/or
`--individual-graphs true`:

```bash
python3 -m darshanflow.post.effective_read manual-analysis/simplified.json \
    --outdir manual-analysis/bandwidth \
    --compact-graphs true --individual-graphs true
```

`io_intensity` uses `--graphs true`:

```bash
python3 -m darshanflow.post.io_intensity manual-analysis/simplified.json \
    --outdir manual-analysis/io --graphs true
```

Graph flags are independent of campaign toggles. Use a fresh output directory
when changing filters or options; the scripts overwrite results without clearing
old CSVs or plots. You can also run a script by path from another directory:

```bash
python3 /path/to/DarshanFlow/darshanflow/post/effective_read.py \
    /path/to/simplified.json --outdir /path/to/bandwidth-results
```

Use `--help` for all options and
[darshanflow/post/README.md](darshanflow/post/README.md) for metric definitions
and graph layouts. Metrics cover POSIX counters, excluding MPI-IO and DXT traces.

## Troubleshooting

DarshanFlow is still under active development. When a campaign fails, first determine whether the problem happened during the build, workload execution, Darshan instrumentation, or post-processing. A run directory keeps the configuration snapshot, launcher, workload output, external timings, raw Darshan logs, and analysis output, so most problems can be investigated without modifying generated files.

### PyDarshan and `libdarshan-util` version mismatch

During JSON conversion, analysis may fail with an error similar to:

```text
FAILED: JSON conversion of <log>.darshan failed with exit code 1:
darshan.discover_darshan.DarshanVersionError:
This version of PyDarshan requires libdarshan-util 3.5.0, but found 3.4.6.
```

This error comes from the analysis environment. PyDarshan requires a compatible version of `libdarshan-util` and refuses to load a different one.

This is separate from `darshan.library` in `campaign.yaml`, which selects the Darshan runtime library preloaded while the workload is executed. Changing that runtime path is therefore not the first fix for this error.

Check the environment in which `analyze` is running:

```bash
python3 -c 'import darshan; print(darshan.__darshanutil_version__)'
which darshan-parser
```

If the environment exposes a different Darshan installation, activate the intended virtual environment or adjust the relevant `PATH` / `LD_LIBRARY_PATH` settings so that PyDarshan and `libdarshan-util` come from compatible installations. Then rerun `analyze`; the raw `.darshan` files do not need to be regenerated.

Automatic handling of multiple Darshan analysis-library versions is not implemented yet.

### `run` cannot find a build, or the build became stale

DarshanFlow identifies a build from the exact contents of `campaign.yaml`. Even changing a comment changes the expected build ID.

If `campaign.yaml` has changed since the last build, generate a new launcher bundle:

```bash
python3 cli.py build my-campaign --target slurm
```

or:

```bash
python3 cli.py build my-campaign --target local
```

The requested execution target must also be enabled in `campaign.yaml`.

Before submitting again, `--dry-run` can be used to check which launcher DarshanFlow resolves:

```bash
python3 cli.py run my-campaign --target slurm --dry-run
```

Do not repair this by editing files under `launchers/`. Generated launchers are snapshots of the campaign configuration and should be rebuilt from the YAML.

### The Slurm job was submitted, but the run is incomplete

`run --target slurm` stops after `sbatch` accepts the job. It does not wait for the allocation or track whether the workload eventually succeeds.

If analysis reports an incomplete run, first check the scheduler state and wait until the job has finished. Then inspect the output produced by the workload:

```text
runs/<RUN_ID>/logs/<case>.txt
```

and the scheduler output, for example:

```text
slurm-<JOB_ID>.out
```

A successful `sbatch` submission only means that Slurm accepted the job. It does not mean that the workload completed successfully.

### The workload ran, but no Darshan logs were produced

For each case, raw logs should appear under:

```text
runs/<RUN_ID>/darshan_logs/<case>/
```

If the directory is empty, start with the corresponding workload log:

```text
runs/<RUN_ID>/logs/<case>.txt
```

A Python exception, missing dataset, invalid environment setup, or failed library preload can stop the workload before a usable Darshan log is written.

If the workload itself completed, inspect the run's `launcher.sh`, `config.yaml`, and `darshan_env.conf`. In particular, verify that the configured `darshan.library` exists on the execution node, that Darshan instrumentation is enabled, and that non-MPI instrumentation is enabled for Python workloads.

Application filters can also remove the processes that were meant to be instrumented. Check `app_include` and `app_exclude` if the program runs normally but no expected Python logs appear.

### Darshan logs exist, but expected records are missing

A `.darshan` file does not guarantee that every file accessed by the workload was retained.

After analysis, inspect:

```text
runs/<RUN_ID>/analysis/<case>/checks/
```

and:

```text
runs/<RUN_ID>/analysis/<case>/simplified.json
```

The simplification stage reports which parent and worker records were retained. If the target dataset is missing, compare its path with the configured `name_include` and `name_exclude` expressions and check the application filters as well.

Record limits may also matter for Python workloads that touch many files. Review `config.max_records` and `modmem` when Darshan reports exhausted record or module memory.

If DXT data is expected, also confirm that DXT was enabled when the experiment was executed.

Changes to instrumentation settings require a new build and a new run. Post-processing cannot recover records that were not collected by Darshan.

### More `.darshan` files than expected

One experimental case does not necessarily correspond to one Darshan file.

With multiprocessing data loaders, the parent Python process and worker processes can be instrumented independently. A case such as:

```text
workers_32
```

may therefore contain many `.darshan` files.

This is expected. DarshanFlow combines the records during simplification and identifies parent and worker processes before computing the metrics. An unexpectedly large number of unrelated logs, however, may indicate that `app_include` / `app_exclude` is too permissive.

### Metrics or plots requested from the CLI are missing

`analyze` uses the `config.yaml` stored inside the run, not the current `campaign.yaml`.

The CLI options can restrict what was enabled in that snapshot, but they cannot enable analysis modes that were disabled when the run was created. For example:

```bash
python3 cli.py analyze my-campaign --run latest --graphs all
```

does not override a run whose stored configuration disabled those graph modes.

Inspect:

```text
runs/<RUN_ID>/config.yaml
```

to see the analysis configuration associated with that run.

Graph generation also requires Matplotlib. `compact` and `individual` are separate graph modes; enabling compact output alone does not produce the individual `io` plots.

### The launcher reports success even though the workload failed

Current launchers pipe workload output through `tee`. In some cases, the status returned by that pipeline can hide a non-zero exit status from the workload itself.

If a case appears successful but its outputs are missing or incomplete, inspect:

```text
runs/<RUN_ID>/logs/<case>.txt
```

for the original workload error. Until pipeline exit propagation is tightened in the launcher, a successful launcher status should not be used by itself as proof that the training script completed correctly.

*If a failure is not covered here, please open an issue with the command that was executed, the reported error, the run's `config.yaml`, and the relevant `logs/<case>.txt` output. For analysis failures, include the corresponding `analysis/<case>/checks/` output when available.*
