# KohraNet (कोहरा नेट): fog nowcasting for North India

**KohraNet forecasts fog 1 to 6 hours ahead across the Indo-Gangetic Plain, from Amritsar to Kolkata. It turns the forecast into road, rail and airport advisories in English and Hindi.**

**Live map:** http://kohranet-frontendbucket-ukyh2p77ij9t.s3-website.ap-south-1.amazonaws.com (updates hourly; choose "Replay a fog night" for 16-17 Jan 2024)

Every winter, dense fog (*kohra*) settles over the plains of North India and shuts down highways, trains and airports. India's Ministry of Road Transport and Highways recorded **5,740 deaths in fog-related road crashes from 2014 to 2021** ([MoRTH data, via The Tribune](https://www.tribuneindia.com/news/punjab/14-lives-lost-daily-in-fog-related-mishaps-467422)). The hours that matter most are when fog *forms*: a driver who leaves Delhi at 11 PM in clear air can hit near-zero visibility near Agra at 2 AM.

KohraNet is a machine-learning nowcast trained on 10 winters of real airport visibility records. Every hour it:

1. pulls the latest airport weather reports (METARs) for 15 airports across the plains,
2. predicts visibility and the chance of fog (< 1 km) and dense fog (< 200 m) for the next 1, 3 and 6 hours,
3. spreads those forecasts into a regional fog map and scores 5 highways and 4 rail lines along their whole length,
4. has **Strands agents (built for Amazon Bedrock; a backup model runs them while our new AWS account is verified)** write bilingual advisories for each sector, and
5. publishes the map and sends an alert when a route newly turns RED.

![KohraNet replay of 17 Jan 2024, 3:30 AM IST](docs/img/dashboard_replay.png)

## Results on winters the model never saw

The model was trained on the winters of 2014-15 to 2021-22, tuned on 2022-23, and tested once on **2023-24 and 2024-25**. It is compared with *persistence* ("if it's foggy now, it will be foggy later"), which is the standard baseline for nowcasting and is hard to beat at short range.

![CSI by horizon](docs/img/csi_by_horizon.png)

| Forecast ahead | Fog CSI, KohraNet / persistence | Dense-fog CSI, KohraNet / persistence | Fog onsets caught* |
|---|---|---|---|
| +1 h | **0.84** / 0.80 | **0.77** / 0.71 | 40% |
| +3 h | **0.70** / 0.55 | **0.54** / 0.40 | 56% |
| +6 h | **0.62** / 0.36 | **0.42** / 0.18 | **66%** |

\*Among hours that were clear at forecast time but foggy at the target time. Persistence catches none of these by definition, and they are the warnings that save lives.

CSI (Critical Success Index) = hits / (hits + misses + false alarms), the standard score for rare-event forecasts. The probabilities also beat climatology: the Brier skill score for fog is 0.79, 0.59 and 0.46 at +1, +3 and +6 h. Test set: about 43,000 station-hours per horizon. All numbers are in [`models/metrics.json`](models/metrics.json).

![CSI by airport](docs/img/csi_by_airport_h6.png)

**Demo night, 16 Jan 2024:** at 2:30 PM IST, six airports had clear air. KohraNet flagged all six for fog by 8:30 PM, with no false alarms, and every one of them fogged in. The dashboard's *Replay* mode plays that night hour by hour and shows each forecast next to what was actually observed.

## How it works

```mermaid
flowchart LR
  subgraph Sources
    A[NOAA Global Hourly<br/>AWS Open Data S3<br/>10 winters, training]
    B[aviationweather.gov<br/>live METARs]
  end
  subgraph AWS
    E[EventBridge Scheduler<br/>hourly] --> L1[Lambda: nowcast<br/>container image]
    B --> L1
    L1 -->|LightGBM x9| S[(S3<br/>snapshots, bulletins,<br/>raw METAR lake)]
    L1 -->|Strands agents| BR[Amazon Bedrock<br/>Nova 2 Lite]
    L1 --> D[(DynamoDB<br/>alert history)]
    L1 --> N[SNS<br/>RED alerts]
    S --> L2[Lambda: API<br/>Function URL]
    D --> L2
    L2 -->|Fog Desk agent| BR
    CF[S3 website, or CloudFront<br/>map dashboard] --> L2
    L1 -.->|fallback key<br/>Secrets Manager| FB[Backup LLM<br/>only if Bedrock blocked]
  end
  A -->|train offline| M[models/]
  M --> L1
```

| Part | What it does | Where |
|---|---|---|
| Data | Parses NOAA's ISD archive, quality-checks it, and builds one row per airport per hour using only reports at or before that hour | [`kohranet/ingest/isd.py`](kohranet/ingest/isd.py) |
| Live feed | Parses raw METAR text. It agrees with NOAA's own decoding on 99.98% of 16,747 Delhi reports | [`kohranet/ingest/metar.py`](kohranet/ingest/metar.py) |
| Features | 41 features: visibility history, dew-point spread and cooling rate, wind, pressure tendency, time of night, and visibility at neighbouring and upwind airports | [`kohranet/features.py`](kohranet/features.py) |
| Model | Per horizon (1, 3, 6 h): a LightGBM regressor for log-visibility plus classifiers for fog and dense fog, with cut-offs chosen on the validation winter | [`kohranet/model.py`](kohranet/model.py) |
| Map | Inverse-distance interpolation to a 0.25° grid, left empty beyond 250 km of any airport rather than guessed; risk sampled every 10 km along each route | [`kohranet/grid.py`](kohranet/grid.py), [`kohranet/corridors.py`](kohranet/corridors.py) |
| Alert levels | RED, ORANGE, YELLOW or GREEN, computed **deterministically** from the model's probabilities | [`kohranet/advisory.py`](kohranet/advisory.py) |
| Agents | Road, rail and air desks (Strands Agents + Bedrock) read the forecast through tools and write the advisory text. A *Fog Desk* orchestrator answers traveller questions by calling the desks as tools | [`kohranet/agents.py`](kohranet/agents.py) |
| Service | Hourly job, API, S3/DynamoDB/SNS writes, alert de-duplication | [`kohranet/service.py`](kohranet/service.py) |
| Model provider | Amazon Bedrock by default. If Bedrock refuses calls for the whole account, the agents switch to a backup model whose key is in Secrets Manager (Anthropic, OpenAI, Gemini or Groq), and Bedrock is re-checked every 5 minutes | [`kohranet/llm.py`](kohranet/llm.py) |
| Infra | SAM template: 2 container Lambdas, EventBridge Scheduler, S3, DynamoDB, SNS, CloudFront (optional) | [`template.yaml`](template.yaml) |
| Dashboard | Leaflet map, horizon toggle, EN/हिंदी, replay with forecast-vs-observed check, chat | [`frontend/`](frontend/) |

**AI safety by design:** the language model never decides an alert level. Agents only write wording around levels the model set. Their output is merged onto the rule-based bulletin by id: unknown ids are dropped, and if every model fails, the rule-based text is published instead. A model failure can make the wording plainer, but it can never change or hide an alert.

## How it was validated

`pytest` runs 76 tests, including:

- **No look-ahead:** changing any data after time *t* leaves every feature at *t* unchanged.
- **Splits by winter**, never by random row, so the test winters are fully unseen.
- **Train/serve parity:** the same hour run through the live METAR path and the training ISD path gives the same forecast. This test caught a real mismatch (SYNOP-only hours in training that never appear live), which was fixed by training on METARs only.
- **Parser accuracy** against NOAA's own decoded values for thousands of real reports.
- **The real Strands agent loop**, with a scripted model, including tool calls, structured output, dropping invented ids and falling back when Bedrock fails.
- **Bad input to the public API** (non-JSON bodies, wrong types, path tricks) returns clean 4xx errors, and a slow model returns 503 instead of hanging.
- **Model-provider fallback**: Bedrock first, backup only when Bedrock is blocked, and the right provider for each key.
- **The AWS pipeline end to end** with `moto`: S3 writes, DynamoDB history, a single SNS alert when a route turns RED and no repeat alert next hour, and the API routes.

## Run it

```bash
python -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt
./scripts/download_data.sh            # ~630 MB from NOAA on AWS Open Data, no account needed
python scripts/build_hourly.py        # parse + data-density report
python scripts/build_features.py      # features + sanity checks
python scripts/train.py               # train, evaluate on test winters, save models/
python -m pytest -q                   # 76 tests
python scripts/build_replays.py && cp -r data/replay frontend/replay
cd frontend && python -m http.server 8000   # open http://localhost:8000, choose "Replay a fog night"
```

**Deploy to AWS** (needs the AWS CLI, the SAM CLI and Docker; Region `ap-south-1` Mumbai by default):

```bash
ALERT_EMAIL=you@example.com ./scripts/deploy.sh
```

This builds the Lambda image, deploys the stack, uploads the replays and the dashboard, and runs the first live nowcast. Bedrock uses the `global.amazon.nova-2-lite-v1:0` inference profile; open Nova 2 Lite once in the Bedrock console playground to confirm your account can use it. Set `USE_AGENTS=0` to run without Bedrock.

New AWS accounts may be blocked from CloudFront and Bedrock until AWS verifies them. In that case deploy with `USE_CLOUDFRONT=0` (the map is served from S3 website hosting), and optionally store a backup model key as a Secrets Manager secret named `kohranet/llm-api-key`, for example `{"GEMINI_API_KEY": "..."}`. The agents use it only while Bedrock is unavailable.

## Limits, stated plainly

- Airports are the only ground truth, so the map between them is interpolated. Cells more than 250 km from an airport are left blank.
- Some airports (Safdarjung, Kota, Agra, Gorakhpur, Bagdogra) report METARs only part of the time. The model handles the gaps, but those sites have fewer test hours.
- Route coordinates are city waypoints, not surveyed alignments.
- This is a research prototype and not an official IMD forecast.

## Data and licences

- Training data: NOAA Global Hourly / Integrated Surface Database, [AWS Open Data registry](https://registry.opendata.aws/noaa-isd/) (`s3://noaa-global-hourly-pds`), public domain.
- Live data: NOAA Aviation Weather Center [Data API](https://aviationweather.gov/data/api/).
- Map outlines: [Natural Earth](https://www.naturalearthdata.com/) (public domain). Basemap tiles © Esri (World Dark Gray Base). Leaflet (BSD-2).

Built for AWS Winter Hacks 2026.
