"""AWS service layer: the hourly nowcast job and the public API.

Storage layout in the S3 bucket:
  raw/metar/YYYY/MM/DD/HH.json      raw METAR records as fetched (data lake for retraining)
  snapshots/latest.json             newest nowcast snapshot
  snapshots/YYYYMMDDTHH.json        snapshot history
  bulletins/latest.json             newest sector bulletin (levels + agent text)
  bulletins/YYYYMMDDTHH.json        bulletin history
  replay/<event>/index.json + *.json  precomputed historical replays for the demo
DynamoDB table (pk = "<SECTOR>#<id>", sk = issued_at): alert history per corridor/airport.
SNS topic: a message whenever a corridor or airport newly turns RED.
"""
from __future__ import annotations

import json
import logging
import os
import pathlib
import re
import time
import urllib.parse
from decimal import Decimal

import boto3
import pandas as pd

from kohranet import advisory as A
from kohranet import model as M
from kohranet import nowcast as N
from kohranet.ingest import live
from kohranet.ingest.metar import metars_to_hourly
from kohranet.stations import STATIONS

log = logging.getLogger(__name__)
log.setLevel(logging.INFO)

MODEL_DIR = pathlib.Path(os.environ.get("MODEL_DIR", pathlib.Path(__file__).resolve().parents[1] / "models"))
TTL_DAYS = 30

_models = None


def models():
    global _models
    if _models is None:
        _models = M.load(MODEL_DIR)
    return _models


def _s3():
    return boto3.client("s3")


def put_json(bucket: str, key: str, obj, cache_seconds: int | None = None):
    extra = {"CacheControl": f"max-age={cache_seconds}"} if cache_seconds is not None else {}
    _s3().put_object(Bucket=bucket, Key=key, Body=json.dumps(obj, ensure_ascii=False).encode(),
                     ContentType="application/json", **extra)


def get_json(bucket: str, key: str):
    from botocore.exceptions import ClientError
    try:
        return json.loads(_s3().get_object(Bucket=bucket, Key=key)["Body"].read())
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") in ("NoSuchKey", "404"):
            return None
        raise


_SAFE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _replay_key(replay: str, t: str, prefix: str = "") -> str:
    if not (_SAFE.match(replay) and _SAFE.match(t)):
        raise KeyError("replay/t")
    return f"replay/{replay}/{prefix}{t}.json"


def _stamp(iso: str) -> str:
    return pd.Timestamp(iso).strftime("%Y%m%dT%H")


def newly_red(prev: dict | None, cur: dict) -> list[dict]:
    """Items that are RED now and were not RED in the previous bulletin."""
    before = {}
    if prev:
        for sector, sec in prev.get("sectors", {}).items():
            for x in sec.get("items", []):
                before[(sector, x["id"])] = x["level"]
    out = []
    for sector, sec in cur["sectors"].items():
        for x in sec["items"]:
            if x["level"] == "RED" and before.get((sector, x["id"])) != "RED":
                out.append({"sector": sector, **x})
    return out


def write_alert_history(table_name: str, bulletin: dict):
    table = boto3.resource("dynamodb").Table(table_name)
    ttl = int(time.time()) + TTL_DAYS * 86400
    with table.batch_writer() as bw:
        for sector, sec in bulletin["sectors"].items():
            for x in sec["items"]:
                item = {"pk": f"{sector.upper()}#{x['id']}", "sk": bulletin["issued_at"], "level": x["level"],
                        "levels": x["levels"], "name": x["name"], "ttl": ttl}
                for k in ("worst_near", "headline_en", "headline_hi"):
                    if x.get(k):
                        item[k] = x[k]
                bw.put_item(Item=json.loads(json.dumps(item), parse_float=Decimal))


BULLETIN_DEADLINE_S = float(os.environ.get("KOHRANET_BULLETIN_DEADLINE_S", "180"))


def _bulletin_with_deadline(snap: dict, deadline_s: float) -> dict | None:
    """Agent bulletin, or None if the model provider is too slow or fails (rule text stays)."""
    import concurrent.futures as cf
    from kohranet.agents import generate_bulletin
    pool = cf.ThreadPoolExecutor(max_workers=1)
    fut = pool.submit(generate_bulletin, snap)
    try:
        return fut.result(timeout=deadline_s)
    except cf.TimeoutError:
        log.warning("agent bulletin exceeded %.0f s; keeping rule-based text", deadline_s)
    except Exception as e:  # noqa: BLE001
        log.exception("agent bulletin failed: %s", e)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return None


def run_nowcast(bucket: str, table: str | None = None, topic_arn: str | None = None,
                records: list[dict] | None = None, use_agents: bool = True, now: pd.Timestamp | None = None) -> dict:
    """One hourly cycle. `records` lets tests inject METAR records instead of calling the live API."""
    now = now or pd.Timestamp.now(tz="UTC")
    records = records if records is not None else live.fetch_awc(hours=30)
    put_json(bucket, f"raw/metar/{now:%Y/%m/%d/%H}.json", records)

    reports = live.awc_records_to_reports(records)
    hourly = metars_to_hourly(reports, {s.icao: s.isd_id for s in STATIONS})
    if hourly.empty:
        raise RuntimeError("no usable METARs fetched; keeping previous snapshot")
    at = hourly.time.max()
    snap = N.build_snapshot(hourly, models(), at)
    snap["source"] = "live"

    rules = A.rule_based_bulletin(snap)
    bulletin = {"issued_at": snap["issued_at"],
                "sectors": {k: {"items": v, "source": "rules"} for k, v in rules["sectors"].items()}}

    prev = get_json(bucket, "bulletins/latest.json")
    stamp = _stamp(snap["issued_at"])
    # Publish the map data and rule-based alerts first, so a slow or rate-limited LLM can never
    # leave the live map stale. AI wording, if it arrives in time, replaces the bulletin text after.
    put_json(bucket, f"snapshots/{stamp}.json", snap)
    put_json(bucket, "snapshots/latest.json", snap, cache_seconds=60)
    put_json(bucket, f"bulletins/{stamp}.json", bulletin)
    put_json(bucket, "bulletins/latest.json", bulletin, cache_seconds=60)

    if use_agents:
        agent_bulletin = _bulletin_with_deadline(snap, BULLETIN_DEADLINE_S)
        if agent_bulletin is not None:
            bulletin = agent_bulletin
            put_json(bucket, f"bulletins/{stamp}.json", bulletin)
            put_json(bucket, "bulletins/latest.json", bulletin, cache_seconds=60)
    if table:
        write_alert_history(table, bulletin)

    red = newly_red(prev, bulletin)
    if red and topic_arn:
        lines = [f"[{r['sector'].upper()}] {r['name']}: RED" + (f" near {r['worst_near']}" if r.get("worst_near") else "")
                 + f" - {r.get('headline_en') or r['action']}" for r in red]
        boto3.client("sns").publish(TopicArn=topic_arn, Subject="KohraNet: dense fog alert"[:100],
                                    Message=f"Issued {snap['issued_at']} UTC\n" + "\n".join(lines))
    log.info("nowcast issued_at=%s stations=%d new_red=%d", snap["issued_at"], len(snap["stations"]), len(red))
    return {"issued_at": snap["issued_at"], "stations": len(snap["stations"]), "new_red": len(red)}


def regenerate_replay_bulletins(bucket: str, replay_id: str, frames: list[str] | None = None) -> dict:
    """Rewrite a stored replay's bulletins with agent text (e.g. once a model provider is available).

    Levels are recomputed deterministically from the stored snapshot; only the wording changes.
    """
    from kohranet.agents import generate_bulletin
    index = get_json(bucket, "replay/index.json") or {"events": []}
    ev = next((e for e in index["events"] if e["id"] == replay_id), None)
    if ev is None:
        raise KeyError(replay_id)
    done, agent_sectors = [], 0
    for t in frames or ev["frames"]:
        snap = get_json(bucket, _replay_key(replay_id, t))
        if not snap:
            continue
        bulletin = generate_bulletin(snap)
        put_json(bucket, _replay_key(replay_id, t, "bulletin_"), bulletin)
        agent_sectors += sum(1 for s in bulletin["sectors"].values() if s.get("source") == "agent")
        done.append(t)
    return {"replay": replay_id, "frames": done, "agent_sectors": agent_sectors}


# ---------------------------------------------------------------- API
def _resp(status: int, body) -> dict:
    # No CORS headers here: the Lambda Function URL's CORS config adds them, and a second
    # Access-Control-Allow-Origin makes browsers reject the response ("*, *").
    return {"statusCode": status, "headers": {"Content-Type": "application/json"},
            "body": json.dumps(body, ensure_ascii=False, default=str)}


def _route(event: dict) -> tuple[str, dict]:
    """Normalise API Gateway (routeKey) and Lambda Function URL (rawPath) events to "METHOD /path"."""
    rk = event.get("routeKey")
    if rk and rk != "$default":
        return rk, event.get("pathParameters") or {}
    method = (event.get("requestContext", {}).get("http", {}).get("method") or event.get("httpMethod") or "GET").upper()
    path = (event.get("rawPath") or "/").rstrip("/") or "/"
    if path.startswith("/history/"):
        return f"{method} /history/{{id}}", {"id": urllib.parse.unquote(path[len("/history/"):])}
    return f"{method} {path}", {}


ASK_DEADLINE_S = float(os.environ.get("KOHRANET_ASK_DEADLINE_S", "75"))


def _json_body(event: dict) -> dict:
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        import base64
        raw = base64.b64decode(raw).decode("utf-8", "replace")
    try:
        body = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        raise ValueError("body must be JSON")
    if not isinstance(body, dict):
        raise ValueError("body must be a JSON object")
    return body


def _ask_with_deadline(snap: dict, q: str) -> str:
    """Fog Desk answer, or TimeoutError if the model provider is too slow (rate limits, hangs)."""
    import concurrent.futures as cf
    from kohranet.agents import fog_desk
    from kohranet import llm

    def run():
        for attempt in range(3):
            try:
                return str(fog_desk(snap)(q))
            except Exception as e:  # noqa: BLE001
                if attempt < 2 and llm.is_quota_error(e) and llm.note_quota_error(e):
                    continue  # this model is out of quota: retry on the next one
                raise

    pool = cf.ThreadPoolExecutor(max_workers=1)
    try:
        return pool.submit(run).result(timeout=ASK_DEADLINE_S)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def handle_api(event: dict, bucket: str, table: str | None = None) -> dict:
    try:
        return _handle_api(event, bucket, table)
    except Exception:  # noqa: BLE001 - never return a bare Lambda error to the browser
        log.exception("api error")
        return _resp(500, {"error": "internal error"})


def _handle_api(event: dict, bucket: str, table: str | None = None) -> dict:
    route, path_params = _route(event)
    params = event.get("queryStringParameters") or {}
    if route.startswith("OPTIONS "):
        return _resp(204, {})
    try:
        if route == "GET /snapshot":
            key = _replay_key(params["replay"], params["t"]) if params.get("replay") else "snapshots/latest.json"
            body = get_json(bucket, key)
            return _resp(200, body) if body else _resp(404, {"error": "not found"})
        if route == "GET /bulletin":
            key = _replay_key(params["replay"], params["t"], "bulletin_") if params.get("replay") else "bulletins/latest.json"
            body = get_json(bucket, key)
            return _resp(200, body) if body else _resp(404, {"error": "not found"})
        if route == "GET /replays":
            return _resp(200, get_json(bucket, "replay/index.json") or {"events": []})
        if route == "GET /history/{id}" and table:
            from boto3.dynamodb.conditions import Key
            res = boto3.resource("dynamodb").Table(table).query(
                KeyConditionExpression=Key("pk").eq(path_params["id"]), ScanIndexForward=False, Limit=48)
            return _resp(200, {"items": res.get("Items", [])})
        if route == "POST /ask":
            try:
                body = _json_body(event)
            except ValueError as e:
                return _resp(400, {"error": str(e)})
            q = body.get("question")
            q = q.strip() if isinstance(q, str) else ""
            if not q or len(q) > 500:
                return _resp(400, {"error": "question must be 1-500 characters"})
            snap_key = _replay_key(body["replay"], body["t"]) if body.get("replay") else "snapshots/latest.json"
            snap = get_json(bucket, snap_key)
            if not snap:
                return _resp(404, {"error": "no snapshot"})
            try:
                answer = _ask_with_deadline(snap, q)
            except Exception as e:  # provider unavailable, rate-limited or too slow
                log.warning("fog desk failed: %s: %s", type(e).__name__, e)
                return _resp(503, {"error": "The Fog Desk is busy or unavailable right now. Please try again shortly."})
            return _resp(200, {"answer": answer, "issued_at": snap["issued_at"]})
        return _resp(404, {"error": f"unknown route {route}"})
    except KeyError as e:
        return _resp(400, {"error": "invalid replay or time" if "replay/t" in str(e) else f"missing parameter {e}"})
