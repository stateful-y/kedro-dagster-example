from kedro.pipeline import Node, Pipeline, pipeline

from kedro_dagster_example import settings
from kedro_dagster_example.pipelines.data_processing.nodes import preprocess_companies


def create_pipeline(**kwargs) -> Pipeline:
    """Preprocess each companies partition, one partition key per Dagster run.

    The node reads and writes partitioned datasets, so kedro-dagster runs it once per
    partition key, in a job with a partition definition. The other nodes of
    `data_processing` run with no key, so they live in a pipeline of their own.
    """
    companies_partitions = Pipeline([
        Node(
            func=preprocess_companies,
            inputs="companies_dagster_partition",
            outputs="preprocessed_companies_dagster_partition",
            name="preprocess_companies_node",
        ),
    ])

    pipes = []
    for namespace, variants in settings.DYNAMIC_PIPELINES_MAPPING.items():
        pipes.append(
            pipeline(
                companies_partitions,
                inputs={"companies_dagster_partition": "companies_dagster_partition"},
                namespace=namespace,
                tags=variants,
            )
        )

    return sum(pipes)
