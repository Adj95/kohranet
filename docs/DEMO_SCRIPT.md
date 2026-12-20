# Demo video script (about 2:45)

Plain English, written to be read aloud. The rules say the video must be at most 3 minutes and must **show** AWS being used, so this version includes about 25 seconds of the real AWS Console.

## 1. Get ready (10 minutes before recording)

**Open these browser tabs, in this order:**
1. **Live map:** http://kohranet-frontendbucket-ukyh2p77ij9t.s3-website.ap-south-1.amazonaws.com. Press Ctrl+Shift+R once and check that the time at the top is from the last hour or two.
2. **Architecture diagram:** `docs/img/architecture.png` from the repo, or the README on GitHub scrolled to the diagram.
3. **AWS Lambda:** sign in at https://console.aws.amazon.com, set the region (top right) to **Asia Pacific (Mumbai) ap-south-1**, then go to Lambda, Functions, **kohranet-NowcastFunction-l4etUbP0twZS**, and open the **Monitor** tab. You should see the Invocations graph with one bar per hour.
4. **EventBridge Scheduler:** go to Amazon EventBridge, then Scheduler, then Schedules, and click **NowcastFunctionHourly**. It shows the schedule `cron(10 * * * ? *)`, which means every hour at 10 past, and the target, which is the Lambda function.
5. **DynamoDB:** go to DynamoDB, Tables, **kohranet-AlertsTable-VK0TV6XGHXYD**, and click **Explore table items**. The rows are the alert history for each route and airport.
6. **S3:** go to S3, **kohranet-databucket-pcbnmye1vngf**, then the `snapshots/` folder. Sort by Last modified so the hourly forecast files show at the top.
7. **Results chart:** `csi_by_horizon.png` from the submission folder.

**Warm up the AI:** in the map's Fog Desk, ask "Can I drive from Delhi to Agra at 5 AM?" once before you record, so the real take answers fast. If it says "busy", wait a minute and try again.

**Screen setup:** use a 1920x1080 screen with browser zoom at 100% (Ctrl+0). Close other notifications. Hide the bookmarks bar if it shows anything personal.

**Recording tool:** any of these works.
- Windows: Xbox Game Bar (Win+Alt+R starts and stops).
- Mac: Cmd+Shift+5, then "Record Entire Screen".
- Either: OBS Studio, or Loom.

Record your voice with the mic close to you, in a quiet room. You can record the screen first and the voice afterwards if that is easier.

## 2. The script

| Time | Show on screen | Say |
|---|---|---|
| 0:00-0:15 | A photo or clip of a foggy highway (your own or licensed) | "Every winter, thick fog covers North India. We call it kohra. Roads, trains and flights slow down or stop. Between 2014 and 2021, fog-related crashes killed more than five thousand seven hundred people on Indian roads." |
| 0:15-0:30 | Tab 1, the live map, in Live mode. Move the mouse over the coloured roads and airports | "This is KohraNet. It predicts fog across North India for the next one to six hours, for drivers, train and air travellers, and the people who run highways. It updates on its own every hour from real airport weather reports." |
| 0:30-0:45 | Click the Roads, Rail and Airports tabs, one after another | "Every highway, rail line and airport gets a simple colour. Green is clear, yellow means fog, and red means dense fog. Each card says where it will be worst and what to do." |
| 0:45-0:52 | Click हिंदी, wait two seconds, then click EN | "Everything also works in Hindi, because most travellers here read Hindi first." |
| 0:52-1:20 | Click "Replay a fog night". Pick **16 Jan 2024**. Drag the slider to Tue 2:30 pm. Pick +6 h. Press play and let the fog grow | "Now a real night: the 16th of January 2024. At 2:30 in the afternoon the air is clear, but KohraNet already warns of fog by evening. Watch it spread across the plains, hour by hour." |
| 1:20-1:32 | Point at the score bar and the "Forecast vs what actually happened" panel | "Here we check the forecast against what really happened. The model never saw this winter while it was learning, and each night shows its honest score." |
| 1:32-1:55 | Click Live. In the Fog Desk, type "Can I drive from Delhi to Agra at 5 AM?" and press Ask. Wait for the answer | "You can also just ask. The Fog Desk is a team of AI agents built with Strands Agents. They read the forecast and answer in plain words. The AI writes the words, but it can never change the alert level. That comes only from the forecast model." |
| 1:55-2:05 | Tab 2, the architecture diagram | "Here is how it runs on AWS. One SAM template builds the whole stack in the Mumbai region." |
| 2:05-2:12 | Tab 4, EventBridge Scheduler, showing `cron(10 * * * ? *)` | "Every hour, EventBridge Scheduler starts our forecast." |
| 2:12-2:19 | Tab 3, the Lambda Monitor tab. Point at the hourly bars in Invocations | "This Lambda function runs the model on live airport reports, all day, every hour." |
| 2:19-2:26 | Tab 6, the S3 `snapshots/` folder, then Tab 5, the DynamoDB items | "Each forecast is saved to S3, which also serves this map, and every alert is kept in DynamoDB. New red alerts go out through SNS." |
| 2:26-2:33 | Stay on DynamoDB, or go back to the map footer that names the model | "The agents are built for Amazon Bedrock. While AWS finishes verifying our new account, they run on a backup model and switch back on their own." |
| 2:33-2:45 | Tab 7, the results chart | "On two winters it had never seen, KohraNet caught two out of three fog events six hours before they formed. Assuming 'no fog now means no fog later' catches none. KohraNet: see the kohra before it sees you." |

About 400 words. If you run long, cut the Hindi row first, then shorten the replay row.

## 3. Upload and submit

1. Watch the whole video once. Check that it is under 3:00 and that no keys, emails or account numbers are readable. Blur them if they are.
2. Upload to YouTube as **Unlisted** or Public. Title: "KohraNet: fog nowcasting for North India on AWS". Paste the live map link and the GitHub repo link in the description.
3. Open the video in a private browser window to check it plays without signing in.
4. Put the YouTube link in the submission form, along with the repo and the writeup.

**If a judge asks about the AI model:** our AWS account is brand new and still being verified, so Bedrock is paused for now. Until then the same agents run on a free backup model (Google Gemini), and they switch back to Bedrock on their own within 5 minutes once it opens. The footer of the map shows which model is writing the text.
