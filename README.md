# Shorts bot

Runs by itself on GitHub Actions. Every 4 hours it posts 1 YouTube Short (max 6 a day) from four lanes, then every Monday it reads the view counts and shifts volume toward the winning lane.

Lanes (edit config.yaml to change anything):

1. gta6: top Twitch clips in the Grand Theft Auto VI category (starts on launch day, 19 Nov 2026)
2. streamers: clips from the streamers listed in config.yaml
3. ai_story: AI "what if", horror and weird history stories with AI voice and visuals
4. cartoon: AI cartoon comedy and fables with recurring characters

Week 1 every lane gets an equal share. Once each lane has 5 videos older than 24 hours, state/weights.json is rewritten and the bot favors the winner. Every lane keeps at least 15 percent so it keeps testing. Reports land in reports/.

## One time setup

1. Create a private GitHub repo and push this folder.
2. Repo Settings, Actions, General, Workflow permissions: Read and write.
3. Add ONE secret named CLIPPER_KEYS with this JSON:

```
{
  "TWITCH_CLIENT_ID": "...",
  "TWITCH_CLIENT_SECRET": "...",
  "YT_CLIENT_ID": "...",
  "YT_CLIENT_SECRET": "...",
  "YT_REFRESH_TOKEN": "...",
  "ANTHROPIC_API_KEY": "recommended: titles and stories (the free fallback model is unreliable)"
}
```

4. YouTube refresh token: run scripts/get_refresh_token.py once (scopes youtube.upload and youtube.readonly), or use the Google OAuth Playground with your own client. Publish the Google consent screen to Production, otherwise the token expires in 7 days.
5. Actions tab, run "Shorts bot" once with Run workflow and read the log.

## How a clip is edited

See docs/style_guide.md for the research behind every rule. In short: start on the first word,
trim dead air, end right after the reaction, webcam box stacked on top of the gameplay, Anton caption
words with the spoken word in yellow, punch in zooms on the loudest reactions, no double captions
when the streamer already burns their own. Static or black screens and clips with too little real
content are skipped.

## Preview before posting

Actions, Shorts bot, Run workflow, tick "preview". Optional: how many Shorts, and one lane only.
It renders without uploading, commits contact sheets plus preview.json (titles, layout, transcript)
to previews/, and attaches the mp4s as an artifact.

## Test locally without uploading

```
pip install -r requirements.txt
python main.py --dry-run
python main.py --edit-only some_clip.mp4
```

## Things to know

- Private uploads: videos from an unaudited YouTube API project can be forced to private. The log prints a warning. Apply for the YouTube API audit if this happens.
- Streamer clips: Twitch clips belong to the streamers. The bot credits them and links the original, but that is not permission. Remove a streamer by adding them to blocklist in config.yaml.
- AI lanes: uploads are flagged as synthetic media. YouTube can demonetize low effort mass produced content, so watch the weekly report.
- AI story and cartoon lanes use the Higgsfield API (paid per second of video, about $0.07 to $0.12 per second, so roughly $3 to $4 per 35 second Short). They only run when HF_API_KEY_ID and HF_API_KEY_SECRET are set as GitHub secrets. daily_cap in config.yaml limits spend (default 1 per lane per day).
- YouTube default API quota (10,000 units a day, about 1,600 per upload) allows about 6 uploads a day. The bot is capped at 6 (config.yaml, upload.max_per_day). Raise it only after Google approves a quota increase.
- AI lanes: daily_cap counts every paid generation attempt in the last 24 hours, including previews and failed runs. If any scene fails, the rest are cancelled and nothing is posted.
