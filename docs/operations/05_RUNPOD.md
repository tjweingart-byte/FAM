# 5. RunPod: the voice

FAM's voice needs a graphics card (GPU). Render has none, so the voice runs
on **RunPod**, which rents GPUs by the second. When a listener plays an
episode, FAM sends each sentence to RunPod and gets audio back.

| | |
|---|---|
| Where | `https://console.runpod.io/serverless` → the endpoint called **FAM** (id `g65qlmwz4sc02u`). If you see other endpoints, leave them alone. |
| How it updates | RunPod rebuilds it from `Main` **by itself** after every merge into `Main`. It takes up to 30 minutes. This does **not** wait for production's Manual Deploy (§762): a voice change reaches listeners when RunPod's build finishes. |
| When it costs money | All the time, for the one **always-on worker** (a rented GPU kept running: about $14 a day, measured on RunPod's bill 22 Nov-4 Dec, §784). Extra ("flex") workers cost only while they run: while speaking, and for their idle timeout after. |
| How many workers | Set in RunPod's console, and nowhere else: FAM reads the console's numbers every minute (§783). The last recorded setting was **Active workers 1, Max workers 2** (§651, 11.18; still one always-on worker on 12.10, §847). |
| Alerts | FAM emails `SUPPORT_EMAIL` within minutes if the voice stops, daily while it is down, and when it is back |

The owner's standing instruction: **nothing about the voice should need
doing by hand.** Day to day, you only look at it when something is wrong.

---

## Task 1. Check the voice is working

1. Open `<production address>/api/health` in Firefox. Filter for `interim`
   (under `tts`) ([how](README.md#reading-the-health-page)).

   > **Check:** `false`. (`true` means listeners hear a placeholder beeping
   > tone instead of the voice.)

2. Filter for `reachable`. Take the one under `tts → remote` (the first
   match), and look at its `state`.

   > **Check:** `ok`.
   >
   > - `unknown` just after a deploy is normal: nothing has spoken yet. Play
   >   one episode (step 3), refresh, and look again.
   > - `failed` is a real problem. The reason is beside it, in `detail`.
   >   Copy it and go to [Task 2](#task-2-episodes-are-stuck-on-generating-the-audio-or-very-slow-to-start).

3. Play a new episode in the production app.

   > **Check:** it speaks in the normal voice. If the always-on worker is
   > busy with another listener, an extra worker starts, which can take
   > 60-90 seconds (a cold start was ~73 s, §329). That is normal.
   >
   > **If not:** nothing after 2 minutes: go to [Task 2](#task-2-episodes-are-stuck-on-generating-the-audio-or-very-slow-to-start).

**The full test**, from the Render Shell ([04 → Task 5](04_RENDER.md#using-the-shell)).
`--speak` makes it produce real audio on the GPU (a few cents); if it has
to start an extra worker it can take 90 seconds:

    python tools/voice_doctor.py --speak

> **Check:** steps 1-5 say `ok`, and step 6 says `ok … bytes, … s of audio
> at 24000 Hz`. If anything is broken it prints the fix beside it, in plain
> words.

---

## Task 2. Episodes are stuck on "Generating the audio", or very slow to start

**First:** was there a merge into `Main` in the last 30 minutes? Then the
voice is probably still being rebuilt. **Wait until 30 minutes after the
merge** and test again before doing anything else.

Then open RunPod → **Serverless** → **FAM** and go down this list. Stop at
the first thing that is wrong.

1. **Is a new version still being built?** Click the **Builds** tab.

   > **Check:** the newest build says **Completed**.
   >
   > **If not:** **Building** means wait (up to 30 minutes after the merge).
   > **Failed** means the previous build is still in use, so this is not the
   > cause. Go on to step 2.

2. **Are requests waiting a long time?** Click the **Requests** tab. Click
   the most recent few.

   > **Check:** **Delay Time** is under about 90 seconds (a GPU waking up).
   >
   > **If not:** several minutes means no GPU could start. Go to step 3.

3. **Are GPUs available?** Click the **Workers** tab.

   > **Check:** workers show as running or idle, not **Throttled**.
   >
   > **If not:** RunPod has no free GPUs of our type right now. Click
   > **Manage** → **Edit Endpoint** → **GPU Configuration**. The ticked
   > types should be the four the owner chose (§651): **16 GB RTX A4500,
   > RTX 4000 Ada; 24 GB RTX A5000, RTX 3090**. **Not** the RTX 4090 (24 GB
   > PRO): it costs more than twice as much per hour. If one of the four is
   > unticked, tell the owner rather than ticking it yourself. If all four
   > are ticked, it is a RunPod shortage. Wait, and tell the owner if it
   > lasts over an hour.

4. **Are the settings right?** **Manage** → **Edit Endpoint**. Compare with
   the last settings on record:

   | Setting | Last on record |
   |---|---|
   | Active workers | `1` (§651) |
   | Max workers | `2` (§651) |
   | Idle timeout | `5` seconds (§651), or about `30` if the owner has taken §783's advice for extra workers |
   | FlashBoot | On |
   | Execution timeout | `600` seconds |

   FAM reads Active and Max workers from here every minute; the health
   page's `tts → remote → workers` shows what it read (`runpod_min` is
   Active, `runpod_max` is Max, `from` is `runpod`).

   > **If one is different:** **do not change it.** These are the owner's
   > cost decisions, and the owner may have changed them since. Write down
   > what you see and tell the owner.

5. **Has the account run out of money?** Click **Billing** in the left menu.

   > **Check:** the balance is positive.
   >
   > **If not:** tell the owner straight away. **TODO(owner):** set up
   > auto-pay or a low-balance alert, and say here who tops it up.
   > (If you cannot open Billing, your role does not allow it: see 01.)

6. Test again ([Task 1](#task-1-check-the-voice-is-working)).

---

## Task 3. The voice is completely down

You got the "voice down" email, or `tts → interim` is `true`.

1. Do **[Task 2](#task-2-episodes-are-stuck-on-generating-the-audio-or-very-slow-to-start)**,
   steps 1-5.
2. **Did a new build break it?** RunPod → FAM → **Builds**. There are two
   cases:
   - **The newest build says Failed.** RunPod is still using the build before
     it, so this did not break the voice. Go on to step 3.
   - **The newest build says Completed, and the voice broke right after it
     finished.** Click the build **before** it → **Rollback** (or **Deploy
     this build**).

     > **Check:** after a few minutes, the voice works again (Task 1).
     > Then find the pull request that changed the voice and revert it
     > ([02 → Undoing a change](02_GITHUB.md#undoing-a-change-revert)).
     > Otherwise RunPod rebuilds the broken version at the next merge.

3. **Is RunPod itself down?** Look at `https://status.runpod.io`.
4. **Are the settings on Render still there?** Render → **FAM** →
   **Environment**.

   > **Check:** `RUNPOD_ENDPOINT_ID` and `RUNPOD_API_KEY` both exist.
   > `VOICE_BACKEND` is `remote`. `REMOTE_VOICE_TRANSPORT` is `runpod`.
   > There is **no** `REMOTE_VOICE_URL` and **no** `RUNPOD_POD`. (The file
   > `render.yaml` still lists `RUNPOD_POD`. Ignore that; it is out of date.)
   >
   > **If not:** do not change or delete anything here yourself. Tell the
   > owner exactly what you see.

5. **Test RunPod directly.** RunPod → FAM → **Requests** tab. Find the box
   for sending a test request (it may be labelled **Run**, **Test** or
   **Request**). Paste exactly this, then send it. It costs a few cents:

       {"input": {"warm": true}}

   > **Check:** within 90 seconds the answer contains `"ready": true`.
   >
   > - **It does:** RunPod is fine, and the problem is between FAM and
   >   RunPod. Run `python tools/voice_doctor.py` in the Render Shell. If it
   >   tells you to change a setting, change only that one
   >   ([04 → Task 4](04_RENDER.md#task-4-change-a-setting-environment-variable))
   >   and tell the owner.
   > - **It does not:** the problem is inside RunPod. Open the **Logs** tab,
   >   copy the last lines, and send them to the owner.

6. Still down after an hour, and none of this explains it: **call the
   owner.**

While the voice is down, FAM does **not** switch to another voice. Episodes
fail with a sentence saying so. That is deliberate. Do not try to set up a
different voice.

---

<a id="after-a-merge-to-main"></a>
## Task 4. After a merge into `Main`

RunPod rebuilds the voice after every merge into `Main`, even when the voice
did not change.

1. RunPod → FAM → **Builds**.

   > **Check:** a new build appears within a few minutes, and says
   > **Completed** within 30 minutes of the merge.
   >
   > **If not:** **Failed** means the old voice keeps working, so listeners
   > are fine. Copy the build log into a Claude session to find out why.

2. Do [Task 1](#task-1-check-the-voice-is-working).

---

## Never

- **Open or change the storage the voice uses** (RunPod → **Storage**, the
  "network volume"). It holds `reference_3.wav` and its consent record: a
  real person's voice, used under a signed consent. You never need to open
  it.
- **Change Active workers, Max workers or the GPU types.** Each always-on
  worker costs about $420 a month (an estimate: RunPod's list price for the
  16 GB class, $0.58 an hour on 11.18, §651, × 730 hours; the bill showed
  $13.75-14.00 a day, §784). That is the owner's decision. FAM follows the
  console by itself within a minute (§783); nothing on Render needs
  changing.
- **Start a "Pod".** A pod for the always-on voice is planned and switched
  off ([HYBRID_VOICE_PLAN.md](HYBRID_VOICE_PLAN.md)); the owner does it.

## Cost

RunPod → **Billing** shows daily spend. Look at it weekly
([10 → weekly](10_RUNBOOKS.md#routine-every-week-about-20-minutes)). About
$14 a day is the always-on worker alone (§784); more than that is extra
workers. A big jump goes to the owner.

`/admin` → **The voice GPU, hours worked a day** (§783) shows how many hours
the GPU worked for listeners and in the background, and says in one sentence
when another always-on worker would pay for itself. That is information for
the owner, not an instruction to change the console.

---

## How the voice sounds: the settings, and the loud notes

**The voice's expression is set in the code, not the console.** Every
episode reads at exaggeration `0.7` and cfg weight `0.35`
(`tts.CHATTERBOX_GENERATION`, the owner's choice on 12.10, §854). A change
to them is a code change like any other, and listeners hear it once RunPod
has rebuilt from `Main`. `/admin` → **How much feeling** lets the owner
listen to other values; it changes nothing for listeners.

**A loud, high note after the words.** Chatterbox sometimes runs on past
its sentence and sings a held note (§856, §879). The voice worker now finds
such a note, takes the sentence again, and, if the second take sings too,
replaces the note with silence of the same length. It is on by default
(`CHATTERBOX_SQUEAL_RETAKE`, set on the RunPod endpoint, never on Render).
Each catch is logged on the worker: RunPod → FAM → **Logs**, search for
`sang a held note`. A few a day is the check working. **If listeners still
report loud noises:** note the episode's title and roughly where in it, and
send them to the owner. Do not change the voice's settings yourself; the
owner decided that the settings, not the check, are what to revisit (§856).

Audio kept from before a fix plays as it was for its week (§856).
