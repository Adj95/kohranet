"""AWS Lambda entry points."""
from __future__ import annotations

import os

from kohranet import service


def nowcast_handler(event, context):
    """EventBridge hourly schedule -> fetch METARs, nowcast, bulletin, alerts."""
    return service.run_nowcast(
        bucket=os.environ["BUCKET"], table=os.environ.get("TABLE"), topic_arn=os.environ.get("TOPIC_ARN"),
        use_agents=os.environ.get("USE_AGENTS", "1") == "1",
    )


def api_handler(event, context):
    """API Gateway HTTP API (payload v2)."""
    return service.handle_api(event, bucket=os.environ["BUCKET"], table=os.environ.get("TABLE"))
