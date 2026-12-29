<p align="center">
  <picture>
    <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/stateful-y/kedro-dagster-example/main/.github/logo_light.png">
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/stateful-y/kedro-dagster-example/main/.github/logo_dark.png">
    <img src="https://raw.githubusercontent.com/stateful-y/kedro-dagster-example/main/.github/logo_light.png" alt="Kedro-Dagster">
  </picture>
</p>

![Powered by Kedro](https://img.shields.io/badge/powered_by-kedro-ffc900?logo=kedro)

This repository aims to demonstrate the [`kedro-dagster`](https://github.com/stateful-y/kedro-dagster) plugin in the context of a real‑world, deployed Kedro project. For a full user guide centered around this example repository, see the [Kedro-Dagster documentation](https://kedro-dagster.readthedocs.io/en/latest/pages/tutorials/example-project/).

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/stateful-y/kedro-dagster/main/docs/assets/example/local_asset_graph_light.png">
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/stateful-y/kedro-dagster/main/docs/assets/example/local_asset_graph_dark.png">
    <img src="https://raw.githubusercontent.com/stateful-y/kedro-dagster/main/docs/assets/example/local_asset_graph_light.png" alt="Kedro-Dagster">
  </picture>
  Asset Lineage Graph
</p>

## Setup

This repo builds on the [Kedro Spaceflights tutorial](https://docs.kedro.org/en/stable/tutorial/spaceflights_tutorial.html), augmented with dynamic pipelines following the [GetInData blog post](https://getindata.com/blog/kedro-dynamic-pipelines/).

> [!NOTE]
> Here, parameters for dynamic pipelines are namespaced via YAML inheritance rather than a custom `merge` resolver.

Additionally, this project makes use of:

- [`mlflow`](https://mlflow.org/) via the [`kedro-mlflow`](https://github.com/Galileo-Galilei/kedro-mlflow) plugin for experiment tracking, model registry, and deployment.
- [`optuna`](https://optuna.org/) through a new Kedro dataset. See the `optuna.StudyDataset` [documentation](https://docs.kedro.org/projects/kedro-datasets/en/kedro-datasets-9.0.0/api/kedro_datasets_experimental/optuna.StudyDataset/) for details.

A variety of Kedro environments highlight how a Kedro + Dagster deployment might look. We assume that each pipeline can be at a different stage—under development, in staging, or in production. The logic for separating dynamic pipelines across environments lives in `settings.py` and `pipeline_registry.py`. The available environments are:

- **local**: for developing and running all pipelines on local data.
- **dev**: for testing new or updated pipelines with larger datasets.
- **staging**: for pipelines ready for production‑like conditions before going live.
- **prod**: for fully deployed pipelines running in production.

In this repo, each environment’s `catalog.yml` points to local data. In practice, you might keep local data only in `local` and configure remote datasets for `dev`, `staging`, and `prod`.

> [!NOTE]
> You may also choose to use separate Git branches for `prod`, `staging`, and various `dev` environments. This enables more controlled deployments and easier rollbacks.

### Jobs, partitions and ordering

The companies data is stored as three partition files. The `companies_partitions` pipeline preprocesses them: its node reads and writes partitioned datasets, so kedro-dagster runs it once per partition key, in a **keyed job** whose partition definition has the keys `10.csv`, `20.csv` and `30.csv`. One run of a keyed job processes one key: key `10.csv` preprocesses the raw file `data/01_raw/companies/1.csv`, `20.csv` preprocesses `2.csv`, and `30.csv` preprocesses `3.csv`. The other nodes of the former `data_processing` pipeline run with no key, so they stay in the `data_processing` pipeline, and its job reads every stored partition.

In `staging` and `prod`, only the keyed jobs have a schedule. Each tick of the `daily` schedule launches three runs of each keyed job, one per key. With more keys, a tick launches more runs at once, and each run loads the Kedro project: Dagster's run queue limits (`max_concurrent_runs`, or tag concurrency limits) bound how many run together. This project does not configure them.

Dagster names each job `<env>__<key>`, where `<key>` is the job's key in `conf/<env>/dagster.yml`. The jobs and schedules of each environment are:

| Environment | Dagster job | Partition keys | Schedule |
| --- | --- | --- | --- |
| `local` | `local__price_predictor_companies_partitions_test1` | `10.csv`, `20.csv`, `30.csv` | none |
| `local` | `local__price_predictor_data_processing_test1` | none | none |
| `local` | `local__price_predictor_data_science_test1` | none | none |
| `local` | `local__price_predictor_model_tuning_test1` | none | none |
| `dev` | `dev__price_predictor_companies_partitions_test1` | `10.csv`, `20.csv`, `30.csv` | none |
| `dev` | `dev__price_predictor_data_processing_test1` | none | none |
| `dev` | `dev__price_predictor_data_science_test1` | none | none |
| `dev` | `dev__price_predictor_model_tuning_test1` | none | none |
| `staging` | `staging__price_predictor__companies_partitions_candidate1` | `10.csv`, `20.csv`, `30.csv` | `price_predictor__companies_partitions_candidate1_daily_schedule` (02:30 every day) |
| `staging` | `staging__price_predictor__data_processing_candidate1` | none | none |
| `staging` | `staging__price_predictor__data_science_candidate1` | none | none |
| `staging` | `staging__reviews_predictor__companies_partitions_candidate1` | `10.csv`, `20.csv`, `30.csv` | `reviews_predictor__companies_partitions_candidate1_daily_schedule` (02:30 every day) |
| `staging` | `staging__reviews_predictor__data_processing_candidate1` | none | none |
| `staging` | `staging__reviews_predictor__data_science_candidate1` | none | none |
| `prod` | `prod__price_predictor__companies_partitions_base` | `10.csv`, `20.csv`, `30.csv` | `price_predictor__companies_partitions_base_daily_schedule` (02:30 every day) |
| `prod` | `prod__price_predictor__data_processing_base` | none | none |
| `prod` | `prod__price_predictor__data_science_base` | none | none |
| `prod` | `prod__reviews_predictor__companies_partitions_base` | `10.csv`, `20.csv`, `30.csv` | `reviews_predictor__companies_partitions_base_daily_schedule` (02:30 every day) |
| `prod` | `prod__reviews_predictor__data_processing_base` | none | none |
| `prod` | `prod__reviews_predictor__data_science_base` | none | none |

The jobs with no key have no schedule. Two sensors of `src/kedro_dagster_example/sensors.py` launch them, for each keyed job, in this order:

1. `collect_<data_processing job>`, for example `collect_staging__price_predictor__data_processing_candidate1`, requests one run of the `data_processing` job once the latest run of every key of the keyed job has succeeded and was created after the latest `data_processing` run. Until then, its tick names the keys it waits for. A failed key stops the collection until that key's latest run succeeds.
2. `train_<data_science job>`, for example `train_staging__price_predictor__data_science_candidate1`, requests one run of the `data_science` job when a run of the `data_processing` job succeeds. A failed `data_processing` run requests nothing.

The sensors pair the jobs by their keys in `dagster.yml`: a keyed job key contains `companies_partitions`, and its two partner jobs have the same key with `data_processing` and `data_science` in its place. A partitioned job whose key does not contain `companies_partitions`, or a keyed job without both partners, fails to load.

The sensors are running by default where a schedule launches the keyed job (`staging` and `prod`). In `local` and `dev`, they are defined but stopped by default.

The sensors count runs of these jobs only, including the runs of a backfill. An asset run does not count: re-run a failed key from the **Partitions** tab of the keyed job, not from the asset page, or the collector keeps waiting for that key.

`evaluate_model` returns the R² score of each trained model, and the dataset `<product>.<variant>.r2_score` logs it to MLflow as the metric of the same name, for example `price_predictor.test1.r2_score`. No node reads it, so it is the asset of the training nodes: `split_data_node`, `train_model_node` and `evaluate_model_node` form one asset definition, whose asset is `<env>/<product>/<variant>/r2_score`, for example `local/price_predictor/test1/r2_score`. The trained `regressor` is not an asset, because `evaluate_model` reads it in the run that tracked it. For the same reason, an asset run launched from the UI runs all its steps in one process: `definitions.py` passes the in-process executor to Dagster, wrapped with `with_kedro_hooks`.

### Job factories

In `staging` and `prod`, `conf/<env>/dagster.yml` defines each kind of job once, as a **job factory**: a job key that contains a `{placeholder}`. Each factory here uses `{product}`, and lists `"{product}"` in `node_namespaces`. kedro-dagster renders one job per product namespace in the environment's pipeline. For example, `"{product}__data_processing_base"` in `prod` renders `price_predictor__data_processing_base` and `reviews_predictor__data_processing_base`. In `staging`, a product added for the environment in `settings.py` gets its jobs without a change to `dagster.yml`. In `prod`, it also needs a `<product>_executor` entry under `executors`, or the definitions fail to load.

The placeholder can also appear in the job's values. In `prod`, the keyed and `data_processing` factories set `executor: "{product}_executor"`, so each product runs with its own executor from the `executors` section: `price_predictor_executor` runs in process, and `reviews_predictor_executor` runs at most 2 processes. The `data_science` factories use the in-process executor `sequential` for both products, because `evaluate_model` reads the model that `train_model` tracked in the same run.

In `local` and `dev`, each job is written out by its name.

To list the factory keys and the jobs they render, without building the Dagster definitions:

```bash
KEDRO_ENV=prod uv run kedro dagster list-patterns -e prod
KEDRO_ENV=prod uv run kedro dagster resolve-patterns -e prod
```

`resolve-patterns` prints one line per job, for example:

```text
price_predictor__data_processing_base  (pipeline=data_processing; namespaces=[price_predictor])
reviews_predictor__companies_partitions_base  (pipeline=companies_partitions; namespaces=[reviews_predictor]; schedule=daily)
```

## Installation

This project uses [uv](https://docs.astral.sh/uv/) for packaging and dependency management. To install:

1. Follow the [uv installation instructions](https://docs.astral.sh/uv/getting-started/installation/).
2. Run the following to sync dependencies (from `uv.lock`) into a new virtual environment:

   ```bash
   uv sync
   ```

3. Activate the virtual environment:

   ```bash
   source .venv/bin/activate
   ```

> [!NOTE]
> Until the next kedro-dagster release, `pyproject.toml` installs kedro-dagster from a pinned commit of its GitHub repository, so `uv sync` needs [git](https://git-scm.com/) on the machine.

## Quick Start

This repository already comes with `kedro-dagster` initialized for each of the available Kedro environments. In practice, this means there is no need to run

```bash
kedro dagster init --env <KEDRO_ENV>
```

and the `definitions.py` file along with the `conf/<KEDRO_ENV>/dagster.yml` configuration files for each Kedro environment are already provided.

### Logging configuration

`conf/logging.yml` uses kedro-dagster's formatter classes. Kedro only imports logging classes from allowlisted modules, so export this before running any Kedro command:

```bash
export KEDRO_LOGGING_MODULE_ALLOWLIST=kedro_dagster
```

CI and the Docker image already set it.

### Running the Pipelines

You can run the Kedro pipelines using `kedro run` as usual. With `KEDRO_ENV` unset, the project uses the `local` environment:

```bash
uv run kedro run
```

For another environment, set `KEDRO_ENV`, for example `KEDRO_ENV=staging uv run kedro run`.

`kedro run --pipeline data_processing` no longer preprocesses the companies partitions: the `companies_partitions` pipeline does. To run both, as `data_processing` did before:

```bash
uv run kedro run --pipelines companies_partitions,data_processing
```

The environment is selected in three ways, depending on the command:

- Plain `kedro` and `dagster` commands, such as `kedro run` and `dagster job execute`, read `KEDRO_ENV`. The settings and the pipeline registry select the products, variants and pipelines from it. `kedro run --env staging` alone loads the `staging` configuration with the `local` pipelines, so set `KEDRO_ENV` instead.
- `kedro dagster dev` and `kedro dagster list defs` read `--env`, which defaults to `local`, and set `KEDRO_ENV` from it. An exported `KEDRO_ENV` does not change them.
- `kedro dagster resolve-patterns` and `kedro dagster list-patterns` read `dagster.yml` from `--env` and the pipelines from `KEDRO_ENV`, so set both, as in `KEDRO_ENV=staging uv run kedro dagster resolve-patterns -e staging`.

To explore the pipelines in the Dagster UI:

```bash
uv run kedro dagster dev --env local
```

You’ll see your Kedro datasets as Dagster assets and your pipelines as Dagster jobs.

A keyed job needs a partition key for each run. To process every key, open the job in the Dagster UI, go to its **Partitions** tab, and launch a backfill of all keys. From the command line, run the job once per key:

```bash
for key in 10.csv 20.csv 30.csv; do
  uv run dagster job execute -m kedro_dagster_example.definitions \
    -j local__price_predictor_companies_partitions_test1 \
    --tags "{\"dagster/partition\": \"$key\"}"
done
```

Without `DAGSTER_HOME`, `dagster job execute` and `kedro dagster dev` each store their runs in a temporary folder that is deleted when the command exits. The runs of this loop then do not appear in the Dagster UI, and the sensors do not see them. To keep the runs and share them, export the same folder in both shells, for example `mkdir -p "$HOME/dagster_home" && export DAGSTER_HOME="$HOME/dagster_home"`.

To chain the jobs in `local` as in `staging`, start the sensors in the Dagster UI: open the **Automation** page, and turn on `collect_local__price_predictor_data_processing_test1` and `train_local__price_predictor_data_science_test1`. The sensors are evaluated by the Dagster daemon, which `kedro dagster dev` starts. Then launch a backfill of the keyed job for every key.

If a `data_science` run fails, re-execute the whole run, not "from failure": its three nodes are linked by in-memory data and the tracked regressor, and kedro-dagster refuses a re-execution that runs only some of them. See the [kedro-dagster upgrade guide](https://kedro-dagster.readthedocs.io/en/latest/pages/how-to/upgrade-from-0-8/).

> [!WARNING]
> Do not launch a `data_processing` job by hand while runs of its keyed job are in progress. The collector sensor counts only keyed runs created after the latest `data_processing` run, so the keyed runs in progress no longer count. The collection then waits for new runs of every key: the next tick of the schedule in `staging` and `prod`, or a new backfill in `local` and `dev`.

The `dev` environments require a Postgres database. First, set the environment variables that the Kedro catalog reads to connect to the database. The container reads `POSTGRES_PORT` too:

```bash
export POSTGRES_USER=dev_user
export POSTGRES_PASSWORD=dev_password
export POSTGRES_HOST=localhost
export POSTGRES_PORT=5432  # or another free port
```

If another program already uses port 5432, set `POSTGRES_PORT` to a free port: the container publishes the database on that port, and the Kedro catalog connects to it.

The container uses Postgres 19. If you started this database before with an earlier Postgres version, remove its old data volume first, because Postgres 18 and later keep their data in another layout (otherwise the container keeps restarting):

```bash
docker compose -f docker/dev.docker-compose.yml down -v
```

Then run the database locally using Docker:

```bash
docker compose -f docker/dev.docker-compose.yml up -d
```

Finally, run the Dagster UI for the desired environment:

```bash
kedro dagster dev --env dev
```

### Deploying the Pipelines

Each Kedro environment maps to its own Dagster code location. One Docker image serves every environment: the environment is chosen when a container starts, with the `KEDRO_ENV` variable (the image defaults to `prod`). Build the image from the repository root:

```bash
docker build -f docker/Dockerfile -t myrepo/kedro-dagster .
```

Then run a pipeline of an environment in it, for example `staging`:

```bash
docker run --rm -e KEDRO_ENV=staging -e KEDRO_LOGGING_MODULE_ALLOWLIST=kedro_dagster myrepo/kedro-dagster kedro run --pipelines companies_partitions,data_processing
```

A Dagster deployment runs the code location server of each environment from this same image, with `KEDRO_ENV` set for that code location (for example, in the code location settings of Dagster on Kubernetes).

After the first deploy of this version to `staging` or `prod`, start each keyed schedule once from the **Automation** page of the Dagster UI: `<keyed job key>_daily_schedule`, for example `price_predictor__companies_partitions_base_daily_schedule` and `reviews_predictor__companies_partitions_base_daily_schedule` in `prod`. kedro-dagster creates schedules stopped, while the sensors start running, so no run starts until the schedules are on. Dagster keeps a started schedule running across later deploys.

See [`kedro-docker`](https://github.com/kedro-org/kedro-plugins/tree/main/kedro-docker) for more information on how to create a Docker image for your Kedro project.
