"""AWS Lambda entry points."""
from __future__ import annotations

import os

from kohranet import service


def nowcast_handler(event, context):
    """EventBridge hourly schedule -> fetch METARs, nowcast, bulletin, alerts.

    An event carrying "records" (AWC-format METAR records) runs on those instead of the live
    feed: used for backfills and for testing the deployed function.
    """
    if isinstance(event, dict) and event.get("replay_bulletins"):
        return service.regenerate_replay_bulletins(os.environ["BUCKET"], event["replay_bulletins"], event.get("frames"))
    records = event.get("records") if isinstance(event, dict) else None
    return service.run_nowcast(
        records=records,
        bucket=os.environ["BUCKET"], table=os.environ.get("TABLE"), topic_arn=os.environ.get("TOPIC_ARN"),
        use_agents=os.environ.get("USE_AGENTS", "1") == "1",
    )


def api_handler(event, context):
    """API Gateway HTTP API (payload v2)."""
    return service.handle_api(event, bucket=os.environ["BUCKET"], table=os.environ.get("TABLE"))
