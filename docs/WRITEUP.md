# KohraNet: a fog nowcast for North India, built on AWS

**Live map:** http://kohranet-frontendbucket-ukyh2p77ij9t.s3-website.ap-south-1.amazonaws.com (updates every hour; try "Replay a fog night" for the 16-17 Jan 2024 event)

## The problem
Every winter, dense fog (*kohra*) covers the Indo-Gangetic Plain, home to hundreds of millions of people from Punjab to West Bengal. Highways, trains and airports slow down or stop. MoRTH data shows **5,740 people died in fog-related road crashes in India from 2014 to 2021**. Official warnings come as district bulletins, and they rarely answer the question a traveller actually has: *will my route be foggy in the next few hours?* The most dangerous hours are the ones when fog forms, when the air is still clear at departure.

## Who it is for
- **Drivers and transport operators** on the expressways and NH-44 who need to decide whether to leave now, wait, or take another road.
- **Rail and air travellers** who want a heads-up on delays before they leave for the station or airport.
- **Highway and district authorities** who can pre-position patrols and fog advisories along the stretch where fog will be worst.

## What it does
Every hour KohraNet:
1. reads the latest weather reports from 15 airports across the plains,
2. forecasts visibility and the probability of fog (< 1 km) and dense fog (< 200 m) for the next 1, 3 and 6 hours,
3. builds a regional fog map and scores 5 highways and 4 rail lines along their full length,
4. writes road, rail and airport advisories in English and Hindi, and
5. sends an alert when a route newly turns RED.

Travellers can also ask the **Fog Desk** in plain English or Hindi, for example "Can I drive Delhi to Agra at 5 AM?", and get an answer grounded in the current forecast.

## Does it work? Measured on winters it never saw
The model was trained on 8 winters (2014-15 to 2021-22) of real airport visibility records, tuned on 2022-23, and scored once on 2023-24 and 2024-25.

| Ahead | Fog CSI: KohraNet vs persistence | Dense fog CSI: KohraNet vs persistence |
|---|---|---|
| +1 h | 0.84 vs 0.80 | 0.77 vs 0.71 |
| +3 h | 0.70 vs 0.55 | 0.54 vs 0.40 |
| +6 h | 0.62 vs 0.36 | 0.42 vs 0.18 |

It beats persistence ("foggy now means foggy later") at every airport. When the air is clear at forecast time, KohraNet catches **66% of the fog that forms within 6 hours**; persistence catches none of it.

On 16 Jan 2024 at 2:30 PM, six airports had clear air. KohraNet flagged all six for fog by 8:30 PM, with no false alarms, and all six fogged in. The dashboard replays that night hour by hour, with each forecast shown next to what was actually observed.

## Where AWS fits
- **AWS Open Data (S3):** 10 winters of NOAA Global Hourly airport observations, the training data.
- **AWS Lambda (container images):** the hourly nowcast job and the API.
- **Amazon EventBridge Scheduler:** runs the nowcast every hour.
- **Strands Agents, built for Amazon Bedrock (Nova 2 Lite):** road, rail and air desk agents read the forecast through tools and write the bilingual advisories. A Fog Desk orchestrator agent calls the desks as tools to answer traveller questions. Our AWS account is new, and AWS has not yet enabled Bedrock on it, so right now the same agents run on a backup model (Google Gemini, key in AWS Secrets Manager). Bedrock is checked every 5 minutes, and the agents move back to it on their own once it opens.
- **Amazon S3:** forecast snapshots, bulletins, replays and a raw-METAR data lake for retraining.
- **Amazon DynamoDB:** alert history per route and airport.
- **Amazon SNS:** RED-alert notifications.
- **Amazon S3 static website hosting:** serves the map dashboard. CloudFront is in the template too (`UseCloudFront=1`); it is switched off only while AWS finishes verifying our new account.
- **AWS SAM:** the whole stack is one template.

## Built to be trusted
- **The AI never sets the alert level.** Levels come from the model's probabilities; agents only write the words. If every model fails, rule-based text is published instead, so a model failure can't hide an alert.
- **No look-ahead and no leakage.** Features at time *t* use only data up to *t* (tested), and the data is split by winter.
- **Live matches training.** A test runs the same hour through the live METAR path and the training path and checks that the forecasts agree. This test caught a real mismatch during the build, and it was fixed.
- 76 automated tests cover the parser, features, model, map, agents (the real Strands loop with a scripted model) the AWS pipeline (with moto), model-provider fallback, bad API input, and a slow or failing AI model (the map and alerts still update on time).

## What's next
Add IMD and INSAT satellite fog products as inputs, add more airfields and highway weather stations, and push alerts to highway authorities' variable message signs.

## AI tools used
- **Claude Code** (Anthropic) helped write and test the code, deploy the stack and draft these docs.
- **Google Gemini** (free tier) writes the advisory text at runtime while Bedrock is unavailable on our account.
