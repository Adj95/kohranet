# Demo video script (about 2:45)

Plain English, written to be read aloud. About 380 words, so a calm pace fits under 3 minutes.

**Before you record**
- Open the live map: http://kohranet-frontendbucket-ukyh2p77ij9t.s3-website.ap-south-1.amazonaws.com
- Hard-refresh it (Ctrl+Shift+R). Keep the README architecture diagram and results chart open in other tabs.
- Type the Fog Desk question once before recording, so the AI is warm and answers fast.

| Time | Show on screen | Say |
|---|---|---|
| 0:00-0:15 | A photo or clip of a foggy highway (your own or licensed) | "Every winter, thick fog covers North India. We call it kohra. Roads, trains and flights slow down or stop. Between 2014 and 2021, fog-related crashes killed more than five thousand seven hundred people on Indian roads." |
| 0:15-0:35 | The live map, Live mode. Move the mouse over the coloured roads and airports | "This is KohraNet. It predicts fog across North India for the next one to six hours. It is for drivers, train and air travellers, and the people who run highways. The map updates on its own every hour from real airport weather reports." |
| 0:35-0:55 | Click the Roads, Rail and Airports tabs, one after another | "Every highway, rail line and airport gets a simple colour. Green is clear. Yellow means fog. Red means dense fog. Each card tells you where it will be worst and what to do." |
| 0:55-1:05 | Click हिंदी, wait two seconds, then click EN | "Everything also works in Hindi, because most travellers here read Hindi first." |
| 1:05-1:35 | Click "Replay a fog night". Drag the slider to Tue, 16 Jan, 2:30 pm. Pick +6 h. Press play and let the fog grow | "Now a real night: the 16th of January 2024. At 2:30 in the afternoon, the air is clear. But KohraNet already warns of fog by the evening. Watch the fog spread across the plains, hour by hour." |
| 1:35-1:50 | Point at the "Forecast vs what actually happened" panel | "This panel checks the forecast against what really happened that night. This is real data, and the model never saw this winter while it was learning." |
| 1:50-2:15 | Click Live. Type in the Fog Desk: "Can I drive from Delhi to Agra at 5 AM?" Press Ask and wait for the answer | "You can also just ask. The Fog Desk is a team of AI agents built with Strands. They read the forecast and answer in plain words. The AI writes the words, but it can never change the alert level. That comes only from the forecast model." |
| 2:15-2:35 | The architecture diagram from the README | "Here is how it runs on AWS. Ten winters of weather data come from NOAA on AWS Open Data. Every hour, EventBridge starts a Lambda function that runs our forecast model. The agents run on Amazon Bedrock. Alerts go out through SNS, history is kept in DynamoDB, and the map is served from S3. One SAM template builds it all." |
| 2:35-2:45 | The results chart | "On two winters it had never seen, KohraNet caught two out of three fog events six hours before they formed. Simply assuming 'no fog now means no fog later' catches none. KohraNet: see the kohra before it sees you." |

**If a judge asks about the AI model:** our AWS account is brand new and still being verified, so Bedrock is paused for now. Until then the same agents run on a free backup model, and they switch back to Bedrock on their own. The footer of the map shows which model is writing the text.
