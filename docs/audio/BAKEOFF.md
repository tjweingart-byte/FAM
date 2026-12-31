# The bake-off: FAM's voice against four hosted ones

Step 6 of the second audio plan (PROBLEMS.md §985, §986). The owner asked for
it on 22 December 2026. It is a **listening test**. No listener's episode is
read by a hosted voice, the app cannot reach the test's code, and choosing one
for production is a separate decision nobody has made.

**Where it stands: a first pass of Mistral and Fish was made on 23 December
2026** (PROBLEMS.md §987). **The owner kept both in the test** the same day. That is
not a choice of either for the app. FAM's own two are still to be recorded;
with them there are the four voices a blind test takes. Alibaba and ElevenLabs
have not been tried.

| First pass: 6 stories, 40 hard sentences, once each | Mistral | Fish |
|---|---|---|
| Voices (Ellie's part, Sinco's part) | Sky, Howard | Rhona, Gareth |
| Failed, or cut off | 0 of 46 | 0 of 46 |
| Words wrong, in the stories | 0.6% | 0.5% |
| Hard sentences right, of the 35 that are scored | 33 | 35 |
| First audio, middle and slowest of six stories | 0.56 s, 0.95 s | 0.78 s, 1.40 s |
| Audio made in a second, slowest story | 7.8 s | 2.3 s |
| Loudness drift between a story's thirds, middle | 3.6 dB | 0.75 dB |
| Cost of the pass, by the harness's count | $0.16 | free model |

One take each: a second could differ. Fish's figures are its free model's, not
the paid one's. First audio is from this harness's machine.

## The field, looked at again on 30 December 2026

PROBLEMS.md §1007. **Best placed: Fish S3 Pro, paid**, once its terms are settled and
the blind test agrees. Nothing here has been heard against FAM's own voice.

| | Elo | List price, a million characters | What stands in the way |
|---|---|---|---|
| Fish S3 Pro | 1340 | $15 (bytes) | No opt-out from training found for self-serve; no agreement on data or uptime below enterprise |
| Voxtral 3.1 | 1344 | $13 | Public preview: changes without notice, no opt-out from data collection, may be retired before release |
| Eleven v4 Turbo | 1346 | $40 | Whether the plain request takes it is undocumented; training on unless switched off |
| Cartesia Sonic 3.6 | 1296 | $38-65 | Price; training on unless switched off. Released, a version can be pinned, Scottish and Australian voices |
| Inworld TTS-2 | 1276 | $12-20 | No Scottish voice; 4,000 characters a request; opt-out unclear |
| Speechify Simba 3.5 | 1300 | $10-15, not $6.58 | Must say it is AI at each use; who owns the audio is not clear |
| Qwen-Audio-4 | 1370 | $20 | Out today. Political news untested; no British preset; on the Pentagon's 1260H list |
| Gemini 3.8 Flash TTS | 1287 | about $28 from 1 January | Not for apps under-18s are likely to use; the voice is reported to change near two minutes |
| Fish Drama 3 | 1279 | $50, not $15 | Dearer and ranked lower than S3 Pro; own weights free only under $500,000 a year |
| StepAudio 3 | 1309 | $14 | 1,000 characters a request; wide licence over the text |
| MOSS 2.0 Pro | 1310 | $2.99 | Terms are for non-commercial use without a separate agreement |

Out: Hume (shut 13 November 2026), OpenAI (its speech models shut 6 January 2027),
Azure HD 2.5, Polly and Kokoro (little above Chatterbox), VibeVoice, Higgs and
Voxtral's open weights (licences). To run ourselves, **Ming-3.0-tts-0.5B** and
**VoxCPM2** are the two worth timing on a card; Chatterbox itself has been
"no longer maintained" since August 2026.

Mistral, Fish, Alibaba's prices, Chatterbox and Drama 3's licence were read on the
providers' own pages, ElevenLabs' too; the rest are search extracts of them, because
this session's network refuses those sites. Read the terms before signing.

**Fish's free model is not its paid one for speed.** On 30 December `s3-pro-free`
took 30.5 s to its first sound and 82 s for 56 s of audio; `s3-pro`, the same
words: 0.19-0.48 s, and 7 seconds of audio a second, two at once included.
Voxtral: 0.45-0.64 s and 8. So the free model is for listening only.

## The voices

| | Voice | Model | List price | Ellie's part | Sinco's part |
|---|---|---|---|---|---|
| A0 | FAM's, exactly as served | Chatterbox | the card | Ellie | Sinco |
| A1 | FAM's, every packet on (§974-§978) | Chatterbox | the card | Ellie | Sinco |
| A2 | Alibaba | `qwen-audio-3.1-tts-plus` | $30 per million characters | `longanfengyue_v3.1` | `xunanchuan_v3.1` |
| A3 | Mistral | `voxtral-mini-tts-3-1` | $13 per million characters | Sky, `voice_1786` | Howard, `voice_3147` |
| A4 | Fish Audio | `s3-pro-free`, then `s3-pro` | free, then $15 per million bytes | Rhona, `3ddbbc59…` | Gareth, `e58a6b7e…` |
| A5 | ElevenLabs | `eleven_v4_turbo` | $40 per million characters | to choose | to choose |

The hosted voices are each provider's own. **Ellie and Sinco are not copied to
anyone**: that needs the rights to those recordings (the plan's D2). So this
compares voices, not engines saying the same voice. A2 and A3 are named only
so there is something to start from; audition them too.

## Running it

It needs `ffmpeg`, and `pip install faster-whisper` to judge the words.

**1. On production's shell (Render), at a quiet hour.** This takes real
episodes FAM wrote ahead (never one a person asked for) and reads them in
FAM's own voice. It needs this branch merged and deployed.

```bash
python tools/bakeoff/run.py freeze
```
```bash
python tools/bakeoff/run.py make A0 A1 --spend 0 --runs 1
```
```bash
python tools/bakeoff/run.py ship
```

The last prints links, good for a day, one for every 40 MB: eight or so for one
reading of everything. Unzip them all into `~/.fam/bakeoff` where the rest will
run. If the shell closes part way, `make` again goes on from where it stopped,
but a deploy empties the folder. `--runs 3` later adds how much a voice varies. Without this step the test uses six house scripts and has no
FAM voice in it.

**2. Anywhere but a deployed service.** Keys come from `DASHSCOPE_API_KEY`,
`MISTRAL_API_KEY`, `FISH_API_KEY` and `ELEVENLABS_API_KEY`; in a cloud session
the network adds them.

```bash
python tools/bakeoff/run.py voices A4
```
```bash
python tools/bakeoff/run.py audition A4 --ellie ID ID --sinco ID ID
```
```bash
python tools/bakeoff/run.py choose A4 ELLIES_ID SINCOS_ID
```
```bash
python tools/bakeoff/run.py make
```

`make` prints the cost and sends nothing until it is given `--spend DOLLARS`,
where it stops. A take already made is not paid for again. A voice is frozen
once it has read anything.

```bash
python tools/bakeoff/run.py measure
```
```bash
python tools/bakeoff/run.py stage1
```

`measure` takes about a quarter of the audio's length on four processor cores:
some four hours for the whole test, so leave it overnight.

**3. The panel.** Pick three finalists from Stage 1, and FAM's best beside them.

```bash
python tools/bakeoff/run.py blind A1 A3 A4 A5
```

Put the `blind` folder anywhere that serves files (`--one-file` makes it a
single page of about 25 MB). **Never send `blind-key.json`.** Each listener
hears six pairs, about 20 minutes, and sends back a short code. Give listeners
`?seat=1`, `?seat=2` and so on, and every pairing is met evenly; without it a
seat is drawn at random. Put the codes in a file, one a line:

```bash
python tools/bakeoff/run.py report --votes codes.txt
```

## What it costs

At list price, for 30 episodes three times each and 40 sentences once: about
160,000 characters a voice if the frozen episodes are as long as the six house
scripts. That is roughly **$4.80 at Alibaba, $2.10 at Mistral, nothing at Fish
(about $2.40 on the paid model) and $6.40 at ElevenLabs** plus its
subscription. `make` prints the figure for the scripts actually frozen. A first
pass, the six house scripts and the forty sentences once each, comes to
**$1.05 for all four**.

## Hearing them on /admin

`/admin/voices` (§997) plays other services' recordings beside FAM's own, a
story at a time, and changes voice at the same sentence. Make the file away
from production, then add it on that page; FAM's own voices record the same
stories from there.

```bash
python tools/bakeoff/trials.py --spend 2
```
```bash
python tools/bakeoff/trials.py --pack voice-recordings.zip
```

It is for the owner's ear. The panel below is what decides.

## The rule for choosing

From the plan, in `tools/bakeoff/report.py`. A hosted voice is out if an ending
is cut off, if under 98% of names and figures are right, if it cannot stay
ahead of the listener (1.3 seconds of audio a second), or if FAM's own voice
clearly beats it. A pairing is won at 12 votes of 15. Between those left, the
cheapest stands unless a dearer one clearly beats it. Under 15 listeners, or
under 6 of them 45 or older, it recommends nothing. Something not measured
never counts as passed.

What it cannot judge is printed at the end of the report: the limit on the
first word's wait (D4), terms, privacy, load, previews, and a fallback.

## What each provider's documents say (read 22 December 2026)

**Alibaba.**
[Request](https://www.alibabacloud.com/help/en/model-studio/qwen-audio-tts-http-api),
[voices](https://www.alibabacloud.com/help/en/model-studio/qwen-audio-tts-voice-list),
[prices](https://www.alibabacloud.com/help/en/model-studio/model-pricing).
- The Plus model has **four voices, none described as native English**. The
  British and American ones are only on the cheaper Flash model, which the plan
  did not pick. A2 may lose for its voices and not its engine.
- The page gives an address per workspace; its own client still uses the shared
  one here. If that is refused, set `DASHSCOPE_HOST`.
- Longest text: not stated.

**Mistral.**
[Speech](https://docs.mistral.ai/studio/audio/text-to-speech/generate-speech),
[request](https://docs.mistral.ai/api/endpoint/audio/speech),
[model](https://docs.mistral.ai/llms/models/voxtral-mini-tts-3-1/llms.txt).
- **A public preview**, out the day before this was written.
- British and American voices; no Scottish or Australian one listed. It may
  withdraw one of its voices at 30 days' notice (its voice list, 23 December).
- A new account is refused (402, `billing_no_api_budget_configured`) until it
  has bought credit **and** turned on pay-as-you-go. No plan is needed.
- Longest text: not stated.

**Fish Audio.**
[Request](https://docs.fish.audio/api-reference/endpoint/openapi-v1/text-to-speech),
[prices](https://docs.fish.audio/developer-guide/models-pricing/pricing-and-rate-limits).
- `s3-pro-free` is the same model at no charge for testing, under fair use.
  `s3-pro` is far quicker (above).
- Charged by the byte: a curly quotation mark is three.
- Its library is mostly voices people uploaded. `voices A4` lists only Fish's
  own, made from a written description and so nobody's, and the ones it has
  licensed. Fish's own include Scottish women and Australian men.

**ElevenLabs.**
[Models](https://elevenlabs.io/docs/overview/models),
[dialogue request](https://elevenlabs.io/docs/api-reference/text-to-dialogue/stream),
[voices](https://elevenlabs.io/docs/overview/capabilities/voices),
[prices](https://elevenlabs.io/pricing/api).
- v4 is served by its dialogue request, one voice being a dialogue of one. Its
  pages show **v4 Turbo over a WebSocket and do not say whether this request
  takes it**. If it is refused, `--model A5=eleven_v4` runs the dearer v4 here
  ($80 per million). A cloud session cannot use a WebSocket.
- At most 2,000 characters a request is advised, so an episode is one or two
  requests: the only hosted voice here that may have a join.
- Its **default voices end on 31 December 2026**. Choose a library voice, which
  needs a paid plan (Starter, $6 a month).

## What to know before trusting a result

- The hosted prices are list prices. Alibaba reports what it charged for; for
  the other three the harness counts the text itself.
- Whisper judges the words, and it mishears. Every wrong name or figure is
  listed in the report for an ear to settle.
- Whisper can also drop the last line of a long take. A missing ending is
  listened to again on its own before it is called cut (§987).
- Since §993 the voice as served already has Packet 3's joins, and since
  §995 and §1002 the figures said right and a thought at a time: A0 and A1 now differ
  by the second takes, and by nobody waiting for A1.
- FAM's own arms go through the finish every episode now gets (§983: rumble cut,
  loud syllables eased, -16 LUFS). The hosted ones are only brought to the same
  loudness. That is how each would be heard today; a hosted voice that was
  adopted would get the finish too.
- A0 and A1 are asked one episode at a time at a quiet hour. Their time to
  first audio starts at the voice, not at a listener's tap.
- FAM's normaliser reads the aircraft "737-800" as "seven hundred thirty-seven
  to eight hundred". Found while building this; not fixed.

## On real episodes (PROBLEMS.md §1008)

The owner chose Mistral on 31 December 2026, over the Fish recommended above. The
recordings are chosen stories; to hear Mistral on whatever FAM writes, set
`MISTRAL_VOICE=1` and `MISTRAL_API_KEY` on the service, then choose Sky or Howard on
/admin/voices, signed in with the account you listen with. Only that account's
plays change. `MISTRAL_DAILY_DOLLARS` (1) stops it for the day.
