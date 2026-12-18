import json
import os
import pathlib

import boto3
import pandas as pd
import pytest
from moto import mock_aws

from kohranet import replay, service
from kohranet.stations import STATIONS

ROOT = pathlib.Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not (ROOT / "models/meta.json").exists()
                                or not (ROOT / "data/raw/2024").exists(), reason="needs model + raw data")

AT = pd.Timestamp("2024-01-23T12:00Z")


@pytest.fixture(scope="module")
def records():
    paths = [ROOT / f"data/raw/2024/{s.isd_id}.csv" for s in STATIONS]
    return replay.records_from_isd_rem([p for p in paths if p.exists()], AT - pd.Timedelta(hours=30), AT)


@pytest.fixture()
def aws():
    os.environ.update(AWS_DEFAULT_REGION="ap-south-1", AWS_ACCESS_KEY_ID="x", AWS_SECRET_ACCESS_KEY="x")
    with mock_aws():
        s3 = boto3.client("s3")
        s3.create_bucket(Bucket="kohra-bucket", CreateBucketConfiguration={"LocationConstraint": "ap-south-1"})
        boto3.client("dynamodb").create_table(
            TableName="kt", BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
            AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}, {"AttributeName": "sk", "AttributeType": "S"}])
        sns = boto3.client("sns")
        topic = sns.create_topic(Name="kohranet")["TopicArn"]
        sqs = boto3.client("sqs")
        q = sqs.create_queue(QueueName="inbox")["QueueUrl"]
        qarn = sqs.get_queue_attributes(QueueUrl=q, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
        sns.subscribe(TopicArn=topic, Protocol="sqs", Endpoint=qarn)
        yield {"s3": s3, "topic": topic, "sqs": sqs, "queue": q}


def test_records_rebuilt_from_real_metars(records):
    assert len(records) > 300
    assert all("rawOb" in r and "obsTime" in r for r in records)


def test_hourly_job_end_to_end(aws, records):
    out = service.run_nowcast("kohra-bucket", "kt", aws["topic"], records=records, use_agents=False, now=AT)
    assert out["issued_at"].startswith("2024-01-23T12:00")
    assert out["stations"] >= 8
    s3 = aws["s3"]
    snap = json.loads(s3.get_object(Bucket="kohra-bucket", Key="snapshots/latest.json")["Body"].read())
    bul = json.loads(s3.get_object(Bucket="kohra-bucket", Key="bulletins/latest.json")["Body"].read())
    assert snap["source"] == "live" and set(bul["sectors"]) == {"road", "rail", "air"}
    assert s3.get_object(Bucket="kohra-bucket", Key="raw/metar/2024/01/23/12.json")
    assert s3.get_object(Bucket="kohra-bucket", Key="snapshots/20240123T12.json")
    items = boto3.resource("dynamodb").Table("kt").scan()["Items"]
    assert any(i["pk"] == "AIR#VIDP" for i in items)


def test_red_alert_sent_once_not_repeated(aws, records):
    service.run_nowcast("kohra-bucket", "kt", aws["topic"], records=records, use_agents=False, now=AT)
    bul = json.loads(aws["s3"].get_object(Bucket="kohra-bucket", Key="bulletins/latest.json")["Body"].read())
    reds = [x for s in bul["sectors"].values() for x in s["items"] if x["level"] == "RED"]
    msgs = aws["sqs"].receive_message(QueueUrl=aws["queue"], MaxNumberOfMessages=10).get("Messages", [])
    assert (len(msgs) == 1) == bool(reds)
    # Same situation again next run -> no repeat alert
    service.run_nowcast("kohra-bucket", "kt", aws["topic"], records=records, use_agents=False, now=AT)
    again = aws["sqs"].receive_message(QueueUrl=aws["queue"], MaxNumberOfMessages=10).get("Messages", [])
    assert again == []


def test_newly_red_logic():
    prev = {"sectors": {"road": {"items": [{"id": "a", "level": "RED"}, {"id": "b", "level": "ORANGE"}]}}}
    cur = {"sectors": {"road": {"items": [{"id": "a", "level": "RED", "name": "A"},
                                          {"id": "b", "level": "RED", "name": "B"}]}}}
    assert [x["id"] for x in service.newly_red(prev, cur)] == ["b"]
    assert len(service.newly_red(None, cur)) == 2


def test_api_routes(aws, records):
    service.run_nowcast("kohra-bucket", "kt", None, records=records, use_agents=False, now=AT)
    r = service.handle_api({"routeKey": "GET /snapshot"}, "kohra-bucket", "kt")
    assert r["statusCode"] == 200 and json.loads(r["body"])["issued_at"].startswith("2024-01-23")
    r = service.handle_api({"routeKey": "GET /history/{id}", "pathParameters": {"id": "AIR#VIDP"}}, "kohra-bucket", "kt")
    assert r["statusCode"] == 200 and len(json.loads(r["body"])["items"]) == 1
    r = service.handle_api({"routeKey": "GET /snapshot", "queryStringParameters": {"replay": "../x", "t": "1"}}, "kohra-bucket")
    assert r["statusCode"] == 400
    r = service.handle_api({"routeKey": "POST /ask", "body": json.dumps({"question": ""})}, "kohra-bucket")
    assert r["statusCode"] == 400
    r = service.handle_api({"routeKey": "GET /nope"}, "kohra-bucket")
    assert r["statusCode"] == 404
    # Lambda Function URL event shape
    furl = {"routeKey": "$default", "rawPath": "/history/AIR%23VIDP", "requestContext": {"http": {"method": "GET"}}}
    r = service.handle_api(furl, "kohra-bucket", "kt")
    assert r["statusCode"] == 200 and len(json.loads(r["body"])["items"]) == 1
    r = service.handle_api({"rawPath": "/snapshot/", "requestContext": {"http": {"method": "GET"}}}, "kohra-bucket")
    assert r["statusCode"] == 200


def test_live_path_matches_isd_path(records):
    """Same hour through the METAR (live) path and the ISD (training) path gives the same forecast."""
    from kohranet import model as M, nowcast as N
    from kohranet.ingest import live
    from kohranet.ingest.metar import metars_to_hourly
    models = M.load(ROOT / "models")
    h_live = metars_to_hourly(live.awc_records_to_reports(records), {s.icao: s.isd_id for s in STATIONS})
    hourly = pd.read_parquet(ROOT / "data/processed/hourly.parquet")
    h_isd = hourly[(hourly.time > AT - pd.Timedelta(hours=30)) & (hourly.time <= AT)]
    a = {s["icao"]: s for s in N.build_snapshot(h_live, models, AT)["stations"]}
    b = {s["icao"]: s for s in N.build_snapshot(h_isd, models, AT)["stations"]}
    common = set(a) & set(b)
    assert len(common) >= 6
    diffs = [abs(a[k]["forecast"]["h3"]["p_fog"] - b[k]["forecast"]["h3"]["p_fog"]) for k in common]
    # Training uses METAR-only ISD rows, so live and training inputs should match almost exactly.
    assert set(a) == set(b)
    assert sorted(diffs)[len(diffs) // 2] < 0.01, diffs
    assert max(diffs) < 0.1, diffs
