# Streamer clip Shorts: style guide

Researched 17 Nov 2026. Two kinds of evidence:

1. **Measured.** I pulled the YouTube Shorts search results for each streamer in our lane (plus "streamer clips") and kept every Short with 1M+ views: about 100 Shorts from about 60 channels. For seven of them I stepped through the video frame by frame to see layout, captions and length. Those numbers are below.
2. **Industry sources.** Vendor blogs and tool docs. They mostly agree with what I measured, but none show their raw data, so treat their numbers as rough.

Our own YouTube Studio retention data beats both. After two weeks, check the retention curve in Studio and update this file.

## Who wins right now

Big channels in our niche (1M+ view Shorts in the sample):

| Channel | Example Short | Views |
|---|---|---|
| DaPlug | Kai Cenat Gets Forced To Take Care Of A Baby On Stream 😂 | 109M |
| Kai Cenat Live (official clip channel) | Kai Cenat Put On Nike Tech For Ice Spice😂 | 58M |
| Kai Cenat Live | Kai Cenat Recreates His Viral Clip😂 | 52M |
| Jynxzi (official) | Smartest Jynxzi Moment 💀 | 44M |
| Arkio | Speed pulled a 500 IQ move after getting caught | 35M |
| ClippingW | Tota Can't Believe This Speed's Old Video 😭😂 | 22M |
| ClippingW | RAKAI turned everyone ZESTY ft Kai & Ray | 14M |
| Aurafy | Lacy Sends Marlon A Sus Message In Front Of Darla! 😂💀 | 13M |
| Zylok | Stable Ronaldo Knows Every Streamer Reference! 😭✌️ | 12M |
| Dillon Mackey | Jynxzi didn't realize he got sent his own clip 😭🌹 | 11M |
| Jynxzi (official) | Sketch Breaks Character On Date | 6.6M |
| Snapclips | Lacy Thinks Tyla Has a Crush on Him 😂💀 | 5.6M |
| CaseOh Moments | CaseOh's Dumbest Hiding Spots Ever 😭 | 15M |
| Rapid Streams | CaseOh Funniest Donations! | 18M |

Links to every Short are at the end.

Two formats dominate:

* **Single moment** (one clip, 15 to 35 s). This is what our bot makes.
* **Ranking or compilation** ("Ranking Funniest Sketch Moments!" 12M, "IShowSpeed Most Viewed Clips With Streamers!" 127M). These are 60 to 130 s with a title card. It's a possible future lane; see the end of this file.

## The edit, rule by rule

### 1. Hook in the first second

* In every Short I stepped through, frame 1 already has motion and someone talking. There is no intro, logo, title card or fade in.
* The first frame is the setup line or action, never dead air. Clip channels cut in about 1 to 3 s before the payoff.
* Industry claim: 50 to 60 percent of drop off happens in the first 3 s, and good Shorts keep 80 percent past 3 s ([Bytecap benchmarks](https://www.bytecap.io/research/youtube-shorts-retention-benchmarks), [OpusClip](https://www.opus.pro/blog/ideal-youtube-shorts-length-format-retention)).

**Bot rule:** cut leading silence. Start on the first spoken word or audio onset, at most 0.15 s before it. If the clip is longer than the target, keep the window that ends just after the loudest reaction. Add a fast 0.35 s zoom settle (1.10x to 1.0x) on the first frame so the opening moves.

### 2. Where they cut

* Single moment Shorts are mostly one continuous take. The cuts are at the start (setup) and the end (right after the reaction).
* Long silences inside the clip are removed: no gaps over about 1 s with nothing said and nothing loud.
* The end comes 0.5 to 1.5 s after the reaction peaks. There is no outro, so the loop restarts straight into the hook.

**Bot rule:** trim internal gaps over 1.1 s that have no speech and low audio, down to 0.35 s. End at most 1.2 s after the last word or loud moment.

### 3. Layout

Measured:

* **Stacked**: facecam on top, gameplay or content below, no gap. ClippingW, Snapclips, CaseOh Moments. The facecam panel is about 40 to 45 percent of the height. The facecam crop contains only the camera, with no strip of game leaking in.
* **Full frame 9:16**: used when the stream is IRL or just chatting, so the face is the content. Kai Cenat Live and Zylok.
* OpusClip's gameplay template is 30 percent cam on top and 70 percent gameplay ([OpusClip docs](https://help.opus.pro/docs/article/layout-and-reframing.md)). The big channels give the cam more room than that because the reaction is the product.
* Letterboxed 16:9 with black bars is a known retention killer ([streamer.guide](https://streamer.guide/guides/how-to-make-and-edit-twitch-clips)). Nobody in the sample did it.

**Bot rule:**

* Facecam found: crop exactly the webcam box (detected from its static border), then stack it on top. The panel is 600 to 840 px tall, depending on the cam's shape, and the gameplay fills the rest.
* Big face (IRL or chatting): full 9:16 crop centered on the face.
* No face: full 9:16 center crop.
* Streamer already burned captions that the 9:16 crop would cut: wide center panel with a blurred fill behind it, so their captions stay readable.

### 4. Captions

Measured on every Short I stepped through:

* One to three words on screen at a time, mostly one.
* ALL CAPS, heavy condensed sans serif (Anton or Bebas style), white with a thick black outline. Emphasis words switch to yellow, green or magenta.
* Big: the word spans about 25 to 45 percent of the frame width.
* Position: on the seam between facecam and gameplay in stacked layouts. Middle of the frame (about 55 to 62 percent down) in full frame layouts.
* No emojis inside captions.
* When the streamer's own captions are already on screen, the good channels don't stack a second set on top of them at the same spot.

Industry: burned captions help because most feed views start muted ([OpusClip](https://www.opus.pro/blog/ideal-youtube-shorts-length-format-retention), [fluxnote](https://fluxnote.io/guides/good-audience-retention-youtube-shorts)).

**Bot rule:**

* Anton font, ALL CAPS, at most 3 words and 16 characters per group.
* The word being spoken turns yellow and pops to 112 percent.
* White with a 9 px black outline.
* Position: the seam in stacked layouts, 60 percent down otherwise.
* Detect burned captions with OCR (sampled frames compared to the transcript). If found, skip ours.

### 5. Zoom punch ins

* Fast punch ins (about 1.1x to 1.2x, under 0.15 s) land on the loudest reaction: a yell, a laugh, a "NAH". Small ones also appear on the first frame.
* No slow Ken Burns drift.

**Bot rule:** up to 3 punch ins at the loudest audio peaks (at least 4 s apart, clearly above the clip's average loudness). Each one is 1.14x in 0.12 s, held about 1.2 s, then released over 0.25 s. In stacked layouts the zoom goes on the facecam panel (the reaction), otherwise on the whole frame.

### 6. Sound effects and music

* None of the measured single moment Shorts added sound effects or music. The stream audio is the content.
* Extra music is a Content ID risk.

**Bot rule:** no added sound. Normalize loudness to about minus 14 LUFS.

### 7. Length

* Measured single moments: 15.0 s, 21.5 s and 31.7 s. Compilations: about 130 s.
* Industry advice is under about 35 s for one moment ([OpusClip](https://www.opus.pro/blog/ideal-youtube-shorts-length-format-retention)).

**Bot rule:**

* Output 15 to 45 s, aiming for about 30.
* Reject source clips under 12 s.
* If the result after trimming is under 12 s, keep it only when the clip is a fast payoff with strong audio peaks. Otherwise skip it.

### 8. Looping end

* Every single moment Short ends hard, right after the reaction, with no end card. The replay starts on the hook, so a rewatch feels natural.

**Bot rule:** hard cut. No fade out, no end screen, no "subscribe" card.

### 9. Titles (measured from 100 titles with 1M+ views)

The pattern is **Name + present tense verb + the concrete situation + 1 or 2 emojis at the end**:

* "Kai Cenat Gets Forced To Take Care Of A Baby On Stream 😂" (109M)
* "Jynxzi didn't realize he got sent his own clip 😭🌹" (11M)
* "Lacy Thinks Tyla Has a Crush on Him 😂💀" (5.6M)
* "Sketch Breaks Character On Date" (6.6M)
* "Speed pulled a 500 IQ move after getting caught" (35M)

Rules that follow from this:

* Streamer's real name first: Kai Cenat, IShowSpeed or Speed, Jynxzi, CaseOh, Asmongold, xQc, Hasan, Stable Ronaldo, Lacy, Sketch. Never the Twitch login.
* 30 to 60 characters. Title Case or sentence case, never all caps except for one emphasis word.
* Says exactly what happens. Curiosity comes from the situation, not from vague bait. "You won't believe" titles were rare in the 1M+ set and common in the under 5K set.
* Emojis at the end: 😭 😂 💀 most common, then 😳 👀 🔥.
* No hashtags in the title. Low view Shorts in the sample stuffed 5 to 10 hashtags in the title. Big ones had none.
* Industry: under about 60 characters reads in full on mobile, and hashtags go in the description ([vidIQ](https://vidiq.com/blog/post/youtube-shorts-titles/), [hashtagtools](https://hashtagtools.io/blog/youtube-shorts-hashtags-title-vs-description-2026)).

### 10. Description and hashtags

* Keep it short: one line saying what happens, credit with a link to the streamer's Twitch and the original clip, then 3 hashtags.
* The first three description hashtags show above the title on Shorts, so use them for: streamer, game or topic, Twitch ([hashtagtools](https://hashtagtools.io/blog/youtube-shorts-hashtags-title-vs-description-2026)). Stay well under 15 hashtags.

### 11. Posting times and volume

* There is no rigorous study for gaming Shorts. Sources disagree ([Hopper](https://hopperhq.com/blog/best-time-to-post-youtube-shorts/), [Bytecap](https://www.bytecap.io/research/best-time-to-post-youtube-shorts), [Eklipse](https://blog.eklipse.gg/basic-knowledge/best-posting-times-gaming-tiktok.html)). The most common advice for gaming is US afternoons and evenings, Friday to Sunday strongest.
* Streams happen at US evening and night, so clips appear a few hours later. Posting fresh clips fast matters more than the exact minute.
* Quota: 6 uploads a day on the default YouTube quota.

**Bot rule:** 1 upload per run, runs every 4 h, max 6 a day, spread evenly. Run times are 00:17, 04:17, 08:17, 12:17, 16:17 and 20:17 UTC. In New York time that's 7:17 pm, 11:17 pm, 3:17 am, 7:17 am, 11:17 am and 3:17 pm. Revisit with Studio data after 2 weeks.

### 12. Clip picking

* Big Shorts are moments that are already famous on Twitch. They have high clip views and they are fresh.
* Several viewers often clip the same moment. Posting two of them looks like a repost.

**Bot rule:**

* Score clips by views, boosted for freshness.
* Group clips from the same VOD within 40 s of each other and keep only the best one.
* Only English. Source length 12 to 60 s.
* Reject static or black screens.
* Prefer a streamer we haven't posted in the last 24 h.

## Future idea: ranking lane

Ranking and compilation Shorts ("Ranking Funniest X Moments") get some of the biggest numbers in the niche (5M to 127M). The bot could stitch the 3 to 5 best clips of one streamer from the week behind a "Ranking X's Funniest Moments This Week" title card. I haven't built this yet.

## Sources

Shorts measured (views as of 17 Nov 2026):

* https://www.youtube.com/shorts/9RZQ9wvxVQY (DaPlug, 109M)
* https://www.youtube.com/shorts/8ipYkWfJBTE (Kai Cenat Live, 58M, 15.0 s, full frame, one word captions)
* https://www.youtube.com/shorts/4uWwbqMXAuU (Kai Cenat Live, 52M)
* https://www.youtube.com/shorts/tfiLeyu02oo (Jynxzi, 44M)
* https://www.youtube.com/shorts/0hafqeSin5I (Arkio, 35M)
* https://www.youtube.com/shorts/9KjE_KOhlGI (ClippingW, 22M, stacked, one word captions on the seam)
* https://www.youtube.com/shorts/vPdlLNvFeI0 (CaseOh Moments, 15M, stacked compilation, title card, 131.9 s)
* https://www.youtube.com/shorts/Gi8NNPYHHLo (Aurafy, 13M)
* https://www.youtube.com/shorts/Q_-MnkakYLo (Zylok, 12M, 31.7 s, full frame)
* https://www.youtube.com/shorts/PnTgeRv9xCQ (Dillon Mackey, 11M)
* https://www.youtube.com/shorts/_hZDerUQZJc (Snapclips, 5.6M, 21.5 s, stacked, one word captions on the seam)
* https://www.youtube.com/shorts/g_FSiqkxtVk (Jynxzi, 6.6M)

Articles and docs:

* OpusClip layout docs: https://help.opus.pro/docs/article/layout-and-reframing.md
* OpusClip length and retention: https://www.opus.pro/blog/ideal-youtube-shorts-length-format-retention
* Bytecap retention benchmarks: https://www.bytecap.io/research/youtube-shorts-retention-benchmarks
* fluxnote retention guide: https://fluxnote.io/guides/good-audience-retention-youtube-shorts
* streamer.guide on editing Twitch clips: https://streamer.guide/guides/how-to-make-and-edit-twitch-clips
* vidIQ on Shorts titles: https://vidiq.com/blog/post/youtube-shorts-titles/
* hashtagtools on title vs description hashtags: https://hashtagtools.io/blog/youtube-shorts-hashtags-title-vs-description-2026
* Hopper on Shorts posting times: https://hopperhq.com/blog/best-time-to-post-youtube-shorts/
* Bytecap on Shorts posting times: https://www.bytecap.io/research/best-time-to-post-youtube-shorts
* Eklipse on gaming posting times: https://blog.eklipse.gg/basic-knowledge/best-posting-times-gaming-tiktok.html
