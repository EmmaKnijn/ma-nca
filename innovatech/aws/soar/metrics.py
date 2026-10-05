import json
import time

NAMESPACE = "Innovatech/SOAR"


def emit_metric(
    metric_name: str,
    value: float = 1.0,
    unit: str = "Count",
    dimensions: dict = None,
    properties: dict = None,
):
    """Emits CloudWatch Embedded Metric Format (EMF) record to stdout.

    CloudWatch Logs automatically extracts these into custom metrics in the
    Innovatech/SOAR namespace without requiring direct CloudWatch API calls.
    """
    if dimensions is None:
        dimensions = {"Service": "SOAR"}

    dim_keys = list(dimensions.keys())

    emf = {
        "_aws": {
            "Timestamp": int(time.time() * 1000),
            "CloudWatchMetrics": [
                {
                    "Namespace": NAMESPACE,
                    "Dimensions": [dim_keys],
                    "Metrics": [{"Name": metric_name, "Unit": unit}],
                }
            ],
        }
    }

    for k, v in dimensions.items():
        emf[k] = v

    emf[metric_name] = value

    if properties:
        for k, v in properties.items():
            emf[k] = v

    print(json.dumps(emf))
