# Demo video script (target 2:45)

| Time | Screen | Voice-over |
|---|---|---|
| 0:00-0:15 | Dark screen, then news footage or photos of a fog-bound expressway (use your own or licensed clips) | "Every winter, fog shuts down North India. Between 2014 and 2021, fog-related crashes killed 5,740 people on Indian roads." |
| 0:15-0:30 | KohraNet map, live mode | "KohraNet forecasts fog across the whole Indo-Gangetic Plain, one to six hours ahead, and turns it into advice for drivers, rail and air travellers." |
| 0:30-1:10 | Switch to *Replay a fog night*, 16 Jan 2:30 PM. Set +6 h, press play, and let the fog grow over the map | "This is 16 January 2024. At 2:30 in the afternoon the air is clear at six airports. KohraNet already says fog by evening. Watch the forecast fill in hour by hour." |
| 1:10-1:30 | Point at the "Forecast vs what actually happened" panel | "And here's what actually happened. This isn't a simulation. These are real observations from that night, and the model had never seen this winter." |
| 1:30-1:50 | Roads tab: click the Yamuna Expressway card, then switch to हिंदी | "Each highway gets a level and the stretch where fog is worst, in English and Hindi." |
| 1:50-2:15 | Type into the Fog Desk: "Can I drive Delhi to Agra at 5 AM?" | "Travellers can just ask. A Strands agent on Amazon Bedrock calls the road, rail and air desks and answers from the forecast. It can never change the alert level." |
| 2:15-2:35 | Architecture diagram from the README | "Under the hood: ten winters of NOAA data from AWS Open Data, a LightGBM model in Lambda run hourly by EventBridge, agents on Bedrock Nova, alerts through SNS, history in DynamoDB, and the map on CloudFront." |
| 2:35-2:45 | Results chart | "On two unseen winters, it catches two-thirds of fog that forms within six hours, where 'fog now means fog later' catches none. KohraNet: see the kohra before it sees you." |
