<p align="center">
  <picture>
    <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/stateful-y/kedro-dagster-example/main/.github/logo_light.png">
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/stateful-y/kedro-dagster-example/main/.github/logo_dark.png">
    <img src="https://raw.githubusercontent.com/stateful-y/kedro-dagster-example/main/.github/logo_light.png" alt="Kedro-Dagster">
  </picture>
</p>

![Powered by Kedro](https://img.shields.io/badge/powered_by-kedro-ffc900?logo=kedro)

This repository aims to demonstrate the [`kedro-dagster`](https://github.com/stateful-y/kedro-dagster) plugin in the context of a real‑world, deployed Kedro project. For a full user guide centered around this example repository, see the [Kedro-Dagster documentation](https://kedro-dagster.readthedocs.io/en/latest/pages/example/).

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/stateful-y/kedro-dagster/main/docs/images/example/local_asset_graph_light.png">
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/stateful-y/kedro-dagster/main/docs/images/example/local_asset_graph_dark.png">
    <img src="https://raw.githubusercontent.com/stateful-y/kedro-dagster/main/docs/images/example/local_asset_graph_light.png" alt="Kedro-Dagster">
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

## Quick Start

This repository already comes with `kedro-dasgter` initialized for each of the available Kedro environments. In practice, this means there is no need to run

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

You can run the Kedro pipelines using `kedro run` as usual

```bash
uv run kedro run --env KEDRO_ENV
```

assuming KEDRO_ENV is an environmental variable set to your target environment (e.g. `local`)

To explore the pipelines in the Dagster UI:

```bash
kedro dagster dev --env <KEDRO_ENV>
```

You’ll see your Kedro datasets as Dagster assets and your pipelines as Dagster jobs.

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
docker run --rm -e KEDRO_ENV=staging -e KEDRO_LOGGING_MODULE_ALLOWLIST=kedro_dagster myrepo/kedro-dagster kedro run --pipeline data_processing
```

A Dagster deployment runs the code location server of each environment from this same image, with `KEDRO_ENV` set for that code location (for example, in the code location settings of Dagster on Kubernetes).

See [`kedro-docker`](https://github.com/kedro-org/kedro-plugins/tree/main/kedro-docker) for more information on how to create a Docker image for your Kedro project.
