/*
 * FamAudio - streaming speech with transport controls.
 *
 * The first version scheduled each incoming chunk and forgot it, which is the
 * cheapest way to play a live stream but makes seeking impossible: there is
 * nothing behind you to go back to. This version keeps every sample it has
 * received in a growing buffer and drives playback from a position cursor, so
 * skip, scrub and speed changes all work on audio that is still arriving.
 *
 * Samples are kept as Int16 (about 2.6 MB per minute) and converted to float
 * only for the short slice being scheduled, which halves the memory a long
 * episode would otherwise hold.
 *
 * Public surface:
 *   FamAudio.play(query, minutes, handlers)
 *   FamAudio.pause() / resume() / stop() / isPaused()
 *   FamAudio.skip(seconds)          - relative, negative to go back
 *   FamAudio.seek(seconds)          - absolute
 *   FamAudio.setRate(multiplier)    - 1 = normal, 1.5 = half again as fast
 *   FamAudio.setPitchLock(bool)     - keep the voice's pitch when speed changes
 *   FamAudio.position() / duration() / isActive()
 */
window.FamAudio = (function () {
  "use strict";

  // How far ahead of the clock to keep audio scheduled, and how much to
  // schedule at once. Short slices keep seek and rate changes responsive.
  var LOOKAHEAD = 0.35;
  var SLICE = 0.25;
  // **Out of sight, the queue is long** (9.29 packet). A page in the
  // background has its timers slowed to about once a second - on a phone,
  // less often than that - so a third of a second of audio queued on an 80ms
  // timer ran dry between ticks and the episode came out in pieces the
  // moment the listener switched apps. Hidden, everything that has arrived is
  // queued, up to this far ahead, in longer slices; responsiveness is what
  // the short queue buys, and nobody can seek a page they are not looking
  // at. Every seek and speed change still rebuilds the queue from scratch.
  var LOOKAHEAD_HIDDEN = 30;
  var SLICE_HIDDEN = 1.0;

  function hidden() {
    try { return document.visibilityState === "hidden"; } catch (e) { return false; }
  }
  function lookahead() { return hidden() ? LOOKAHEAD_HIDDEN : LOOKAHEAD; }
  function slice() { return hidden() ? SLICE_HIDDEN : SLICE; }
  // While the episode is still being written, never seek closer than this to
  // the end of what has arrived. Landing exactly on the edge starves the
  // player: nothing is left to schedule, playback stops dead, and further
  // skips appear to do nothing because the cursor is already pinned there.
  var TAIL_MARGIN = 2.0;

  var ctx = null;
  var controller = null;
  var timer = null;
  var handlers = {};
  var token = 0;

  var pcm = null;          // Int16Array, grown as the stream arrives
  var totalSamples = 0;    // how much of `pcm` is real audio
  var keepable = false;    // the server said this audio may be kept (§161)
  var episodeId = "";      // which episode this stream is (X-FAM-Episode, §173)
  var sampleRate = 22050;
  var cursor = 0;          // next sample to schedule
  var playHead = 0;        // ctx time at which `cursor` will be heard
  var rate = 1;
  var sources = [];
  var streamDone = false;
  var ended = false;
  var active = false;
  /* True while audio has arrived and the caller has asked to start it later
     (`handlers.startGate`). The stream keeps filling the buffer; nothing is
     scheduled, so nothing is heard. The loading screen uses it to finish
     checking off its steps before the first word (§148). */
  var held = false;

  /* ---- Recovering, and saying what happened (§685) --------------------
   *
   * The 11.16 report: "My episode paused 2/3 of the way through and did not
   * continue" (Android web). The web player kept no record of what playback
   * did, so the report could not say which of three things it was:
   *
   *  - **The stream broke** part-way. Before this, everything stopped the
   *    moment it did - the audio already here was thrown away mid-word - and
   *    nothing asked again. Now what has arrived plays on, and a stream that
   *    names its episode (X-FAM-Episode) is asked for again by that id
   *    (`?episode=`, which replays and never writes), up to three times,
   *    skipping the samples already here: what the iPhone player does
   *    (§653's "reconnects"). An episode that is not kept answers 409; the
   *    listener hears everything that arrived, then is told it broke off.
   *  - **The browser suspended the audio** on its own (another app took
   *    the sound, the screen locked). The pause button still said playing,
   *    so the first tap paused and nothing happened. Now the player asks
   *    once to carry on; if the browser will not, the controls say paused,
   *    so one tap plays.
   *  - **The audio ran dry** waiting for the voice and resumed only on the
   *    next timer tick, which a hidden page gets about once a minute. Now
   *    audio that arrives into an empty queue is scheduled at once.
   *
   * Every one of these is written to `log`, which a Report a problem sends
   * (`playbackLog`), as the iPhone's does.
   */
  var log = [];
  var logStart = 0;
  var MAX_LOG = 400;
  var wantPaused = false;  // the listener paused; any other suspension was not them
  var dryAt = -1;          // when the queue ran out of audio mid-stream
  var brokenOff = null;    // the stream broke for good: told once what arrived has played
  var phase = "idle";

  function note(line) {
    var now = (typeof performance !== "undefined" && performance.now) ? performance.now() : Date.now();
    if (!logStart) logStart = now;
    log.push("+" + ((now - logStart) / 1000).toFixed(1) + "s " + line);
    if (log.length > MAX_LOG) log.splice(0, log.length - MAX_LOG);
  }
  function secs(samples) { return (samples / sampleRate).toFixed(1) + "s"; }

  function playbackLog() {
    if (!log.length) return "";
    var head = "web player, " + phase +
      (ctx ? ", context " + ctx.state + ", at " + secs(positionSamples()) +
             " of " + secs(totalSamples) + " arrived" +
             (streamDone ? " (all of it)" : "") : "") +
      (hidden() ? ", page hidden" : "");
    return head + "\n" + log.join("\n");
  }

  /* The browser, not the listener, stopped the clock: ask once to go on,
     and if it will not, say paused so one tap resumes. */
  function watchContext(c, myToken) {
    try {
      c.onstatechange = function () {
        if (myToken !== token || c !== ctx) return;
        note("audio context " + c.state + (wantPaused ? " (the listener paused)" : ""));
        if (c.state === "running" && wantPaused) {
          // Safari ends an interruption by running again on its own; the
          // controls say paused, so the listener's pause wins.
          var stopping = c.suspend();
          if (stopping && stopping.catch) stopping.catch(function () {});
          return;
        }
        if (c.state === "running" || wantPaused || ended || !active) return;
        holdMediaChannel();
        var asked = c.resume();
        if (asked && asked.catch) asked.catch(function () {});
        setTimeout(function () {
          if (myToken !== token || c !== ctx || c.state === "running"
              || wantPaused || ended || !active) return;
          note("the browser kept the audio paused; the controls say paused");
          if (handlers.onInterrupted) handlers.onInterrupted();
        }, 700);
      };
    } catch (e) {}
  }

  /* ---- Speed without pitch -------------------------------------------
   *
   * `playbackRate` on a buffer source resamples: 1.5x speech comes back a
   * fifth higher, which on a voice this app spent a year choosing is the
   * wrong trade. So above 1x and below it, the samples are time-stretched
   * instead - WSOLA, the standard overlap-add with the next frame nudged to
   * wherever it correlates best, which is what keeps a vowel from doubling
   * and a consonant from stuttering.
   *
   * It is switchable, and 1x costs nothing: at exactly normal speed the
   * stretcher is bypassed and the samples are scheduled as they always were.
   *
   * The accounting below is unchanged and that is the point. One second of
   * wall clock still consumes `rate * sampleRate` source samples - WSOLA
   * advances its read pointer by exactly that - so `positionSamples`, seek,
   * the scrub bar and TAIL_MARGIN all keep working without knowing this
   * exists. The only difference is that the buffer handed to Web Audio is
   * already the right length, so the node itself plays at 1.
   */
  var pitchLock = true;
  //: Analysis/synthesis frame, about 46ms at 22.05kHz. Long enough to hold a
  //: pitch period of any adult voice, short enough not to smear a plosive.
  var FRAME = 1024;
  var HOP = FRAME >> 1;
  //: How far WSOLA may slide a frame to find the best splice, and how coarse
  //: the search is. Both are a deliberate quality-for-CPU trade: a full
  //: sample-by-sample search over the whole overlap is ~20x this work for a
  //: difference nobody has reported hearing, and this runs on a phone on the
  //: main thread while an episode is still downloading.
  var SEEK_RADIUS = 160;
  var SEEK_STEP = 4;
  var CORR_STEP = 4;
  //: Hann window, built once. Rebuilt never: FRAME is a constant.
  var WINDOW = (function () {
    var w = new Float32Array(FRAME);
    for (var i = 0; i < FRAME; i++) {
      w[i] = 0.5 - 0.5 * Math.cos(2 * Math.PI * i / FRAME);
    }
    return w;
  })();
  //: The half-frame carried from the last overlap-add, the fractional read
  //: position, and where the previous frame was actually taken from. Cleared
  //: on every seek and every rate change, because both invalidate the splice.
  var olaTail = null;
  var olaRead = 0;
  var olaPrev = 0;

  function resetStretch(fromSample) {
    olaTail = null;
    olaRead = fromSample;
    olaPrev = fromSample;
  }

  function reset() {
    if (timer) { clearInterval(timer); timer = null; }
    if (controller) { try { controller.abort(); } catch (e) {} controller = null; }
    stopSources();
    if (ctx) { var c = ctx; ctx = null; c.close().catch(function () {}); }
    pcm = null; totalSamples = 0; cursor = 0; playHead = 0;
    streamDone = false; ended = false; active = false; rate = 1; held = false;
    resetStretch(0);
  }

  function stopSources() {
    for (var i = 0; i < sources.length; i++) {
      try { sources[i].onended = null; sources[i].stop(); } catch (e) {}
    }
    sources = [];
  }

  function append(int16) {
    if (!pcm) pcm = new Int16Array(sampleRate * 60);
    if (totalSamples + int16.length > pcm.length) {
      var bigger = new Int16Array(Math.max(pcm.length * 2, totalSamples + int16.length));
      bigger.set(pcm.subarray(0, totalSamples), 0);
      pcm = bigger;
    }
    pcm.set(int16, totalSamples);
    totalSamples += int16.length;
    if (dryAt >= 0 && ctx) {
      note("refilled after " + (ctx.currentTime - dryAt).toFixed(1) + "s without audio");
      dryAt = -1;
      tick();  // at once: a hidden page's timer may not come for a minute
    }
  }

  /* Current playback position in samples, derived from the audio clock so it
     stays correct across pauses (a suspended context stops advancing). */
  function positionSamples() {
    if (!ctx) return 0;
    var aheadSeconds = Math.max(0, playHead - ctx.currentTime);
    return Math.max(0, cursor - aheadSeconds * rate * sampleRate);
  }

  /* Whether the stretcher is doing anything. At 1x it is not, and the old
     path runs exactly as it did - which is also what makes this safe to
     switch off. */
  function stretching() {
    return pitchLock && Math.abs(rate - 1) > 0.01;
  }

  /* Where the next frame reads best from, within SEEK_RADIUS of where the
     clock says it should. The template is the source that would have followed
     the previous frame had we not skipped ahead, so the splice is chosen to
     continue the waveform rather than to land on a grid. */
  function bestOffset(want) {
    var template = olaPrev + HOP;
    var best = want, bestScore = -Infinity;
    var lo = Math.max(0, want - SEEK_RADIUS);
    var hi = Math.min(totalSamples - FRAME, want + SEEK_RADIUS);
    if (template + HOP > totalSamples || hi < lo) return Math.max(0, Math.min(want, hi));
    for (var at = lo; at <= hi; at += SEEK_STEP) {
      var score = 0;
      for (var i = 0; i < HOP; i += CORR_STEP) {
        score += pcm[template + i] * pcm[at + i];
      }
      if (score > bestScore) { bestScore = score; best = at; }
    }
    return best;
  }

  /* One block of time-stretched output, or null when there is not enough
     source to make one yet. Advances `cursor` by the source it consumed, so
     everything above this function keeps counting in source samples. */
  function stretchedBlock() {
    var frames = Math.max(1, Math.round(slice() * sampleRate / HOP));
    var out = new Float32Array(frames * HOP);
    var step = HOP * rate;          // source consumed per synthesis hop
    var wrote = 0;

    for (var f = 0; f < frames; f++) {
      var want = Math.round(olaRead);
      var take = want, pad = false;
      if (want + FRAME > totalSamples) {
        // Not enough source for a whole frame. Mid-stream that means wait;
        // at the end of the episode it means finish on what is left, zero
        // padded, rather than clipping the last word.
        if (!streamDone) break;
        if (want >= totalSamples) break;
        pad = true;
      } else {
        take = bestOffset(want);
      }

      var head = olaTail || new Float32Array(HOP);
      var tail = new Float32Array(HOP);
      for (var i = 0; i < FRAME; i++) {
        var at = take + i;
        var sample = at < totalSamples ? (pcm[at] / 32768) * WINDOW[i] : 0;
        if (i < HOP) { head[i] += sample; } else { tail[i - HOP] = sample; }
      }
      out.set(head, wrote);
      wrote += HOP;
      olaTail = tail;
      olaPrev = take;
      olaRead += step;
      if (pad) { olaRead = totalSamples; break; }
    }

    if (!wrote) return null;
    var buf = ctx.createBuffer(1, wrote, sampleRate);
    buf.getChannelData(0).set(out.subarray(0, wrote));
    cursor = Math.max(cursor, Math.min(totalSamples, Math.round(olaRead)));
    return buf;
  }

  /* One block of plain output: the samples as they are, played by the node at
     `rate`. What this did before the stretcher existed. */
  function plainBlock() {
    var end = Math.min(cursor + Math.floor(slice() * sampleRate), totalSamples);
    var length = end - cursor;
    if (length <= 0) return null;
    var buf = ctx.createBuffer(1, length, sampleRate);
    var out = buf.getChannelData(0);
    for (var i = 0; i < length; i++) out[i] = pcm[cursor + i] / 32768;
    cursor = end;
    return buf;
  }

  /* Keep the clock fed. Runs on a timer so it also picks up newly arrived
     audio after the buffer has run dry. */
  function tick() {
    if (!ctx || !active || held) return;

    var ahead = lookahead();
    while (playHead - ctx.currentTime < ahead && cursor < totalSamples) {
      var stretch = stretching();
      var buf = stretch ? stretchedBlock() : plainBlock();
      if (!buf) break;

      var src = ctx.createBufferSource();
      src.buffer = buf;
      // Already the right length when stretched, so the node plays it
      // straight; resampled by the node otherwise.
      src.playbackRate.value = stretch ? 1 : rate;
      src.connect(ctx.destination);

      var when = Math.max(playHead, ctx.currentTime + 0.02);
      src.start(when);
      sources.push(src);
      src.onended = (function (node) {
        return function () {
          var idx = sources.indexOf(node);
          if (idx >= 0) sources.splice(idx, 1);
          // An ended slice is an event, not a timer, so it still arrives
          // promptly in the background: top the queue up from here too.
          if (hidden()) tick();
        };
      })(src);

      playHead = when + buf.duration / (stretch ? 1 : rate);
    }

    var drained = cursor >= totalSamples && ctx.currentTime >= playHead - 0.05;
    if (!ended && streamDone && drained) {
      ended = true;
      active = false;
      phase = "ended";
      note("ended at " + secs(totalSamples));
      releaseMediaChannel();
      if (handlers.onEnd) handlers.onEnd();
    } else if (!ended && brokenOff && drained) {
      // Everything that arrived has been heard; now say it broke off.
      ended = true;
      active = false;
      phase = "broke off";
      note("played all " + secs(totalSamples) + " that arrived; telling the listener");
      releaseMediaChannel();
      if (handlers.onError) handlers.onError(brokenOff);
    } else if (!streamDone && drained && totalSamples && dryAt < 0) {
      dryAt = ctx.currentTime;
      note("ran out of audio at " + secs(totalSamples) + "; waiting for more");
    }
  }

  /* Restart scheduling from `sample`, discarding anything already queued.
     Used by seek and by rate changes, which both invalidate the queue. */
  function rescheduleFrom(sample) {
    if (!ctx) return;
    stopSources();
    cursor = Math.max(0, Math.min(Math.floor(sample), totalSamples));
    // The carried half-frame belongs to audio that is no longer going to be
    // heard. Keeping it would overlap-add the old position onto the new one,
    // which is a click on every seek and every speed change.
    resetStretch(cursor);
    playHead = ctx.currentTime;
    ended = false;
    tick();
  }

  /* ---- Playing with the ringer switch off ------------------------------
   *
   * On an iPhone, Web Audio is "ambient" sound by default: it obeys the
   * silent switch, so a listener with the ringer off heard nothing at all
   * (PROBLEMS.md §127). Media - a podcast, a video - ignores the switch, and
   * the page has to say that this is media. Two ways, because iOS has had
   * two:
   *
   *  - `navigator.audioSession.type = "playback"`, the proper answer, on
   *    Safari 16.4 and later.
   *  - For older iOS, a looping silent <audio> element playing alongside:
   *    while an HTML media element plays, iOS moves the page's whole audio
   *    session - Web Audio included - onto the media channel. It is silence,
   *    so it is heard by nobody; it is paused whenever the episode is, so the
   *    lock screen never claims something is playing when it is not.
   *
   * Started from inside `play`, which runs in the tap that asked for the
   * episode - the one moment iOS lets a page start a media element.
   */
  var mediaEl = null;

  function silentWavUri() {
    // Half a second of 8 kHz 8-bit mono silence, built here rather than
    // shipped as a file: a 44-byte header and 4,000 samples at the midpoint.
    var n = 4000, bytes = new Uint8Array(44 + n), v = new DataView(bytes.buffer);
    function str(at, s) { for (var i = 0; i < s.length; i++) bytes[at + i] = s.charCodeAt(i); }
    str(0, "RIFF"); v.setUint32(4, 36 + n, true); str(8, "WAVE");
    str(12, "fmt "); v.setUint32(16, 16, true); v.setUint16(20, 1, true);
    v.setUint16(22, 1, true); v.setUint32(24, 8000, true); v.setUint32(28, 8000, true);
    v.setUint16(32, 1, true); v.setUint16(34, 8, true);
    str(36, "data"); v.setUint32(40, n, true);
    for (var i = 44; i < bytes.length; i++) bytes[i] = 128;
    var bin = "";
    for (var j = 0; j < bytes.length; j++) bin += String.fromCharCode(bytes[j]);
    return "data:audio/wav;base64," + btoa(bin);
  }

  function preferPlaybackSession() {
    try {
      if (navigator.audioSession && navigator.audioSession.type !== "playback") {
        navigator.audioSession.type = "playback";
      }
    } catch (e) { /* not supported here; the media element below covers it */ }
  }

  function holdMediaChannel() {
    preferPlaybackSession();
    // Where the session type exists it is the whole answer, and the silent
    // element would only add a lock-screen "Now Playing" entry with nothing
    // behind it - one whose pause button pauses the silence, not the episode.
    if (typeof navigator !== "undefined" && navigator.audioSession) return;
    try {
      if (!mediaEl) {
        mediaEl = document.createElement("audio");
        mediaEl.setAttribute("playsinline", "");
        mediaEl.setAttribute("x-webkit-airplay", "deny");
        mediaEl.preload = "auto";
        mediaEl.loop = true;
        mediaEl.src = silentWavUri();
      }
      var started = mediaEl.play();
      if (started && started.catch) started.catch(function () {});
    } catch (e) { /* never let this be the reason an episode does not play */ }
  }

  function releaseMediaChannel() {
    try { if (mediaEl) mediaEl.pause(); } catch (e) {}
  }

  // Going out of sight: queue the long way at once rather than on the next
  // (now throttled) tick. Coming back needs nothing - the queue already
  // scheduled keeps playing, and the short one resumes as it drains.
  try {
    document.addEventListener("visibilitychange", function () {
      if (ctx && active) note(hidden() ? "page hidden" : "page shown");
      // Back in sight with the clock stopped by the browser, not the
      // listener (§685): carry on.
      if (!hidden() && ctx && active && !wantPaused && !ended
          && ctx.state !== "running" && ctx.state !== "closed") {
        var asked = ctx.resume();
        if (asked && asked.catch) asked.catch(function () {});
      }
      tick();
    });
  } catch (e) {}

  // The session type is harmless to set early and costs nothing, so the first
  // touch anywhere sets it - which covers a play started a beat after a tap.
  try {
    ["touchend", "click"].forEach(function (type) {
      document.addEventListener(type, preferPlaybackSession, { once: true, capture: true });
    });
  } catch (e) {}

  /* ---- Opus over the stream (§242) -----------------------------------
   *
   * A browser that can decode Opus (WebCodecs' AudioDecoder) asks for it and
   * receives about a sixteenth of the bytes. The server answers in
   * "fam-opus v1" (`audio_codec.py` on the server is the other half):
   *
   *   repeated:  u16 big-endian length N > 0, then one Opus packet of N bytes
   *   last:      u16 0, then u32 big-endian - the episode's length in samples
   *
   * with `X-FAM-Audio-Format: opus` and `X-FAM-Opus-Preskip` (the encoder's
   * start-up delay, in 48 kHz samples). Decoded packets go into the same
   * Int16 buffer PCM fills, after the pre-skip is dropped and trimmed to the
   * end marker's length - so the scheduler, seek, speed, captions and the
   * offline shelf never learn which arrived. A server that cannot send Opus
   * answers with PCM and without the header, and is played as PCM.
   *
   * Decoded as it arrives. A replay may come instead as a link to its kept
   * Ogg Opus file in R2 (§252); `oggOpus` below turns that file into these
   * same packets, so it is decoded by this same code.
   */
  var opusSupport = null;

  function canDecodeOpus() {
    if (opusSupport) return opusSupport;
    opusSupport = Promise.resolve(false);
    try {
      if (typeof AudioDecoder === "function" && AudioDecoder.isConfigSupported) {
        opusSupport = AudioDecoder.isConfigSupported(
          { codec: "opus", sampleRate: 24000, numberOfChannels: 1 })
          .then(function (r) { return !!(r && r.supported); })
          .catch(function () { return false; });
      }
    } catch (e) { /* no decoder here: PCM, exactly as before */ }
    return opusSupport;
  }

  /* A browser with no Opus decoder of its own may still read a whole Ogg
     Opus file with decodeAudioData (§294) - Safari, mostly. Such a browser
     streams first plays as PCM, as before, but a replay is a link to the
     file in the bucket, decoded whole, instead of PCM through the server.
     Asked once, of 0.1 s of silence encoded exactly as kept audio is. */
  var OGG_OPUS_PROBE = "T2dnUwACAAAAAAAAAAA+u2WqAAAAAHZkTj8BE09wdXNIZWFkAQE4AcBdAAAAAABPZ2dTAAAAAAAAAAAAAD67ZaoBAAAA5kVVRwE0T3B1c1RhZ3MMAAAATGF2ZjYzLjEuMTAyAQAAABQAAABlbmNvZGVyPUxhdmY2My4xLjEwMk9nZ1MABPgTAAAAAAAAPrtlqgIAAAC5xTLTBhUWFhYWFmgL5ME27MWNjElIR1/gygE15uyegGgHyXIn4UTqVfHwwNF8ZRwImhhUbwBoB8l5yMlXwKISI/pTJS21WuG9g2DAaAfJecjJV8CiEiP6UyUttVrhvYNgwGgHyXnIyVfAohIj+lMlLbVa4b2DYMBoB8l5yMlXwKISI/pTJS21WuG9g2DA";
  var wholeSupport = null;

  function decodeWhole(bytes, rate) {
    var Offline = window.OfflineAudioContext || window.webkitOfflineAudioContext;
    if (!Offline) return Promise.reject(new Error("No audio decoder here."));
    // An offline context at the stream's rate, so the file is decoded at it
    // rather than resampled to the speakers' rate.
    var off = new Offline(1, 1, rate);
    return new Promise(function (resolve, reject) {
      // Both forms: older Safari's decodeAudioData takes callbacks only.
      var p = off.decodeAudioData(bytes, resolve, reject);
      if (p && p.then) p.then(resolve, reject);
    });
  }

  function canDecodeOggFile() {
    if (wholeSupport) return wholeSupport;
    wholeSupport = Promise.resolve(false);
    try {
      var raw = atob(OGG_OPUS_PROBE);
      var bytes = new Uint8Array(raw.length);
      for (var i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
      wholeSupport = decodeWhole(bytes.buffer, 24000)
        .then(function (buf) { return !!(buf && buf.length > 0); })
        .catch(function () { return false; });
    } catch (e) { /* PCM through the server, exactly as before */ }
    return wholeSupport;
  }

  function freshLog(what) {
    log = [];
    logStart = 0;
    wantPaused = false;
    dryAt = -1;
    brokenOff = null;
    phase = "starting";
    note(what);
  }

  function play(query, minutes, h, context, voice, listener) {
    handlers = h || {};
    stop();
    var myToken = ++token;
    active = true;
    freshLog("asked " + JSON.stringify(String(query).slice(0, 120)) + ", " + minutes + " min");
    holdMediaChannel();

    ctx = new (window.AudioContext || window.webkitAudioContext)();
    watchContext(ctx, myToken);
    controller = new AbortController();
    timer = setInterval(tick, 80);
    resetStretch(0);

    var url = "/api/audio?q=" + encodeURIComponent(query) +
              "&minutes=" + encodeURIComponent(minutes) + "&fmt=FMT" +
              (context ? "&context=" + encodeURIComponent(context) : "") +
              (voice ? "&voice=" + encodeURIComponent(voice) : "") +
              // What they tapped, so myFAM can rank. *Who* is listening is no
              // longer sent: it comes from the session cookie, which rides
              // along automatically and cannot be set by this script.
              // The play is still recorded from the audio request rather than
              // a separate call, because a play that reached the server is a
              // fact and a client-side report of one is a claim.
              (listener && listener.topicId ? "&topic_id=" + encodeURIComponent(listener.topicId) : "") +
              // Explore replays only. The server refuses to generate on a miss,
              // so a stale card costs a 409 rather than a model call.
              (listener && listener.cachedOnly ? "&cached_only=true" : "") +
              // Documents, photos and links the listener attached. Sent as ids
              // because the text was extracted when they were added - the
              // generation path never parses a file or fetches a page.
              (listener && listener.attach ? "&attach=" + encodeURIComponent(listener.attach) : "") +
              // A question the listener typed themselves (a Go Deeper): held
              // to their AI answer like a search (consent.py).
              (listener && listener.own ? "&own=1" : "") +
              // A private search (§282): the server records no play and
              // keeps what it writes off every feed.
              (listener && listener.private ? "&private=1" : "") +
              // Which surface the tap came from (§147): only a search picks
              // its voice and length, and only a search goes on Explore.
              (listener && listener.surface ? "&surface=" + encodeURIComponent(listener.surface) : "") +
              // The myFAM mix this plays from (§656): a free listener hears
              // half of one, counted on the server.
              (listener && listener.mix ? "&mix=" + encodeURIComponent(listener.mix) : "") +
              // A shared playlist's page (§741): which public playlist and
              // which day's edition, so the server can tell this kept
              // episode is one of them - a guest may hear only that.
              (listener && listener.playlist ? "&playlist=" + encodeURIComponent(listener.playlist)
                + "&day=" + encodeURIComponent(listener.day || "") : "") +
              // A voice picked for this search on purpose (§447): only then
              // is a cached episode voiced again in it; otherwise it plays in
              // the voice it is already kept in.
              (listener && listener.voicePicked ? "&voice_picked=1" : "") +
              // The episode a Go Deeper follows, by its id: the server reads
              // what it said, so the follow-up goes past it.
              (listener && listener.heard ? "&heard=" + encodeURIComponent(listener.heard) : "") +
              // One heard episode, replayed exactly (§173): the listening
              // history. Never generates - a 409 if it is no longer kept.
              (listener && listener.episode ? "&episode=" + encodeURIComponent(listener.episode) : "") +
              // A name that means two things (§426): a client that can ask
              // says so, and the reading the listener chose is part of the
              // episode's key - sent on every request about this episode.
              (listener && listener.askReading ? "&ask_reading=1" : "") +
              (listener && listener.reading ? "&reading=" + encodeURIComponent(listener.reading) : "");

    keepable = false;
    episodeId = "";
    // Asked again after a break (§685): PCM, whatever came first - Opus
    // framing need not be the same bytes twice, samples are.
    var askedUrl = url;
    var serverRate = 0;
    var retries = 0;
    var deliverTo = null;
    // Where to stream the episode if a link to its kept audio will not play,
    // and this play's own abort signal: a skip must cancel its R2 download
    // even if another play has started since.
    var streamUrl = "";
    var ctl = controller;
    var linkedOpus = true;
    // What the wait in front of the first sample is waiting on, said as it
    // happens (`handlers.onStage`): "found" when the server has answered
    // with the episode, "arriving" when its first audio bytes reach this
    // device. Each is said once per play, from the real event - Explore
    // shows them as its loading steps and holds nothing for them.
    var said = {};
    function stage(name) {
      if (said[name] || myToken !== token) return;
      said[name] = true;
      if (handlers.onStage) handlers.onStage(name);
    }
    function arriving(reader) {
      return { read: function () {
        return reader.read().then(function (r) {
          if (!r.done) stage("arriving");
          return r;
        });
      } };
    }
    ctx.resume().then(canDecodeOpus).then(function (opus) {
      if (opus) return { opus: true, whole: false };
      return canDecodeOggFile().then(function (whole) {
        return { opus: false, whole: whole };
      });
    }).then(function (can) {
      // Opus where this browser can decode it, PCM everywhere else. A browser
      // that decodes Opus may be handed a replay as a link (§252), and so
      // may one that decodes the file only whole (§294).
      var fmt = can.opus ? "opus" : "pcm";
      linkedOpus = can.opus;
      streamUrl = url.replace("&fmt=FMT", "&fmt=" + fmt) + "&link_failed=1";
      url = url.replace("&fmt=FMT", "&fmt=" + fmt + (can.opus || can.whole ? "&link=1" : ""));
      // A request that never reached the server is marked, so the caller can
      // tell "no connection" from a bug further down (§161's offline play).
      return fetch(url, { signal: controller.signal }).catch(function (e) {
        if (e && e.name !== "AbortError") e.network = true;
        throw e;
      });
    }).then(function handle(res) {
      if (!res.ok) {
        return res.json().catch(function () {
          return { error: "Request failed (" + res.status + ")" };
        }).then(function (body) {
          var err = new Error(body.error || "Request failed");
          // A refusal is not all the same kind of "no". The server says which
          // limit said it and, for an allowance, what the limit was and when
          // it comes back - so the interface can raise the limit screen
          // instead of flashing a toast the listener cannot act on.
          err.status = res.status;
          err.refusedBy = body.refused_by || "";
          err.quota = body.quota || null;
          // The listener has not said yes to their words going to the AI
          // provider (consent.py): the interface asks, then starts again.
          err.consent = res.headers.get("X-FAM-Consent") || "";
          // 300: a name in the question means more than one thing (§426).
          // The caller asks which, then plays again with `reading`.
          if (res.status === 300 && body.readings) {
            err.readings = body.readings;
            err.likeliest = body.likeliest || "";
            // The one of them that is a team they follow (§1032): theirs,
            // taken without asking.
            err.chosen = body.chosen || "";
          }
          throw err;
        });
      }
      sampleRate = serverRate = Number(res.headers.get("X-Sample-Rate")) || 22050;
      stage("found");
      var cacheState = res.headers.get("X-FAM-Cache") || "";
      keepable = res.headers.get("X-FAM-Keepable") === "1";
      episodeId = res.headers.get("X-FAM-Episode") || "";
      note("first byte (cache " + (cacheState || "-") + ", " +
           (res.headers.get("X-FAM-Audio-Link") === "1" ? "link"
            : res.headers.get("X-FAM-Audio-Format") === "opus" ? "opus" : "pcm") +
           ", " + sampleRate + " Hz" + (episodeId ? "" : ", no episode id") + ")");

      var first = true;

      // Samples in, from either format: buffered, and the first ones start
      // the episode (or hand the start to the caller's gate).
      function deliver(int16) {
        if (!int16.length) return;
        append(int16);
        if (!first) return;
        first = false;
        var begin = function () {
          if (myToken !== token || !ctx) return;
          if (held) note("released for the first word");
          held = false;
          phase = "playing";
          playHead = ctx.currentTime;
          tick();
          if (handlers.onFirstAudio) handlers.onFirstAudio();
        };
        if (handlers.startGate) {
          // The caller starts it. Told whether this was a replay,
          // because a replay has no steps to finish first.
          held = true;
          note("first audio; held for the loading steps");
          handlers.startGate(begin, { cache: cacheState });
        } else {
          note("first audio");
          begin();
        }
      }
      deliverTo = deliver;

      if (res.headers.get("X-FAM-Audio-Link") === "1") {
        // A replay read straight from the bucket (§252). If the file will not
        // play before a sample of it has (a bucket without CORS for this
        // site, an object gone), the episode is streamed instead and the
        // server is told, so the fallback is counted rather than invisible.
        return res.json().then(function (body) {
          return (linkedOpus ? playLinked : playWhole)(body, deliver, myToken, ctl, arriving, stage);
        }).catch(function (err) {
          if ((err && err.name === "AbortError") || myToken !== token || !first) throw err;
          return fetch(streamUrl, { signal: ctl.signal }).catch(function (e) {
            if (e && e.name !== "AbortError") e.network = true;
            throw e;
          }).then(handle);
        });
      }

      var reader = arriving(res.body.getReader());
      if (res.headers.get("X-FAM-Audio-Format") === "opus") {
        return pumpOpus(reader, Number(res.headers.get("X-FAM-Opus-Preskip")) || 0,
                        deliver, myToken, true);
      }

      return pumpPcm(reader, deliver, myToken, 0);
    }).catch(function failed(err) {
      if (err && err.name === "AbortError") return;
      if (myToken !== token) return;
      if (!totalSamples || (err && err.status)) {
        // Nothing arrived (or the server said no): the failure it was.
        if (retries) {
          note("asked again and refused" + (err && err.status ? " (" + err.status + ")" : "") +
               ": " + (err && err.message || err));
          return giveUp(err);
        }
        note("failed before any audio: " + (err && err.message || err));
        active = false;
        phase = "failed";
        if (handlers.onError) handlers.onError(err);
        return;
      }
      note("stream broke at " + secs(totalSamples) + " arrived: " + (err && err.message || err));
      // Asked again only by the episode's own id, at the rate it arrived at:
      // anything else could splice a different episode onto this one.
      if (!episodeId || sampleRate !== serverRate || retries >= 3) return giveUp(err);
      retries += 1;
      var wait = Math.pow(2, retries);
      note("asking again in " + wait + "s, try " + retries + " of 3");
      var again = askedUrl.replace("&fmt=FMT", "&fmt=pcm") + "&reconnect=1" +
        (/[?&]episode=/.test(askedUrl) ? "" : "&episode=" + encodeURIComponent(episodeId));
      setTimeout(function () {
        if (myToken !== token || !active) return;
        fetch(again, { signal: ctl.signal }).then(function (res) {
          if (!res.ok) {
            var e = new Error("The episode is not kept (" + res.status + ").");
            e.status = res.status;
            throw e;
          }
          return res;
        }).then(handleAgain).catch(failed);
      }, wait * 1000);
    });

    function handleAgain(res) {
      var rate = Number(res.headers.get("X-Sample-Rate")) || 22050;
      if (rate !== serverRate) {
        // Spliced at another rate it would play at the wrong speed.
        var e = new Error("The episode came back at " + rate + " Hz, not " + serverRate + ".");
        e.status = res.status;
        throw e;
      }
      note("reconnected; skipping the " + secs(totalSamples) + " already here");
      return pumpPcm(res.body.getReader(), deliverTo, myToken, totalSamples * 2);
    }

    /* Plays what arrived, then says it broke off (`tick`). */
    function giveUp(err) {
      if (myToken !== token) return;
      var e = new Error("The connection dropped part-way through, so this episode stops here.");
      e.brokeOff = true;
      e.cause = err;
      brokenOff = e;
      note("not asking again; playing out the " + secs(totalSamples) + " that arrived");
      tick();
    }
  }

  /* Raw 16-bit PCM off a response, after dropping `skip` bytes (a
     reconnect's front, already here). */
  function pumpPcm(reader, deliver, myToken, skip) {
    var leftover = new Uint8Array(0);
    var received = 0;
    function pump() {
      return reader.read().then(function (r) {
        if (myToken !== token) return;
        if (r.done) {
          if (received === 0 && !skip) throw new Error("The server sent an empty briefing.");
          streamDone = true;
          note("all " + secs(totalSamples) + " arrived");
          tick();
          return;
        }
        var bytes = r.value;
        if (skip > 0) {
          var drop = Math.min(skip, bytes.length);
          skip -= drop;
          bytes = bytes.subarray(drop);
          if (!bytes.length) return pump();
        }
        received += bytes.length;
        // A 16-bit sample can straddle a chunk boundary; carry the odd byte.
        if (leftover.length) {
          var merged = new Uint8Array(leftover.length + bytes.length);
          merged.set(leftover, 0); merged.set(bytes, leftover.length);
          bytes = merged;
        }
        var usable = bytes.length - (bytes.length % 2);
        leftover = bytes.slice(usable);
        if (usable) {
          deliver(new Int16Array(
            bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + usable)));
        }
        return pump();
      });
    }
    return pump();
  }

  /* Read "fam-opus v1" off the response, decode it, and deliver Int16 at the
     stream's rate. A decoder that outputs at a multiple of that rate (48 kHz
     is common) is decimated: the voice holds nothing above half the stream's
     rate, so every n-th sample loses nothing. */
  function pumpOpus(reader, preskip48, deliver, myToken, needsMarker) {
    var streamRate = sampleRate;
    var preskip = Math.round((preskip48 || 0) * streamRate / 48000);
    var dropped = 0;        // pre-skip samples dropped so far
    var finalLength = -1;   // from the end marker, once it arrives
    var pending = new Uint8Array(0);
    var received = 0;
    var stamp = 0;
    var failure = null;

    var decoder = new AudioDecoder({
      output: function (data) {
        try {
          if (myToken !== token) return;
          var n = data.numberOfFrames;
          var f32 = new Float32Array(n);
          data.copyTo(f32, { planeIndex: 0, format: "f32-planar" });
          var step = Math.round(data.sampleRate / streamRate) || 1;
          if (data.sampleRate !== streamRate * step && !totalSamples && !dropped) {
            // An unexpected rate before anything was kept: play at its rate.
            preskip = Math.round(preskip * data.sampleRate / streamRate);
            sampleRate = streamRate = data.sampleRate;
            step = 1;
          }
          var count = Math.ceil(n / step);
          var out = new Int16Array(count);
          for (var i = 0, j = 0; i < n; i += step, j++) {
            var v = f32[i];
            out[j] = v >= 1 ? 32767 : v <= -1 ? -32768 : Math.round(v * 32767);
          }
          if (dropped < preskip) {
            var cut = Math.min(preskip - dropped, out.length);
            dropped += cut;
            out = out.subarray(cut);
          }
          deliver(out);
        } finally {
          data.close();
        }
      },
      error: function (e) { failure = e; },
    });
    decoder.configure({ codec: "opus", sampleRate: streamRate, numberOfChannels: 1 });

    function feed(bytes) {
      var buf = bytes;
      if (pending.length) {
        buf = new Uint8Array(pending.length + bytes.length);
        buf.set(pending, 0); buf.set(bytes, pending.length);
      }
      var at = 0;
      while (finalLength < 0 && at + 2 <= buf.length) {
        var size = (buf[at] << 8) | buf[at + 1];
        if (size === 0) {
          if (at + 6 > buf.length) break;
          finalLength = ((buf[at + 2] << 24) >>> 0) + (buf[at + 3] << 16) +
                        (buf[at + 4] << 8) + buf[at + 5];
          at += 6;
          break;
        }
        if (at + 2 + size > buf.length) break;
        decoder.decode(new EncodedAudioChunk({
          type: "key", timestamp: stamp, data: buf.subarray(at + 2, at + 2 + size) }));
        stamp += 20000;
        at += 2 + size;
      }
      pending = buf.slice(at);
    }

    function pump() {
      return reader.read().then(function (r) {
        if (myToken !== token) return;
        if (failure) throw failure;
        if (r.done) {
          return decoder.flush().then(function () {
            // Closed first: a skip during the flush must not leave a decoder
            // open (browsers cap how many may be).
            try { decoder.close(); } catch (e) {}
            if (myToken !== token) return;
            if (failure) throw failure;
            // Exactly the episode's length: the encoder's last frame is
            // padded, and a caption must never run past the voice.
            if (finalLength >= 0 && totalSamples > finalLength) totalSamples = finalLength;
            if (needsMarker && finalLength < 0 && received > 0) {
              // The server writes the end marker only after the whole
              // episode (§903): a stream that ended without it broke, and
              // ending it as finished is the cut-off a listener heard as
              // the episode stopping. It is asked for again by its id, or
              // played out and said to have broken off.
              var cut = new Error("The stream ended without its end marker.");
              throw cut;
            }
            streamDone = true;
            note("all " + (totalSamples / sampleRate).toFixed(1) + "s arrived" +
                 (finalLength >= 0 ? "" : " (no end marker)"));
            if (received === 0) throw new Error("The server sent an empty briefing.");
          });
        }
        received += r.value.length;
        feed(r.value);
        return pump();
      });
    }
    return pump().catch(function (err) {
      try { decoder.close(); } catch (e) {}
      throw err;
    });
  }

  /* A replay's kept audio, read from the bucket by the link the server signed
     (§252), and decoded by `pumpOpus` like the stream. */
  function playLinked(body, deliver, myToken, ctl, arriving, stage) {
    return fetch(body.link, { signal: ctl.signal }).then(function (file) {
      if (!file.ok) throw new Error("The kept audio answered " + file.status + ".");
      return oggOpus(arriving(file.body.getReader()), Number(body.frames) || 0);
    }).then(function (opened) {
      return pumpOpus(opened.reader, opened.preskip, deliver, myToken);
    });
  }

  /* The same file for a browser that decodes Ogg Opus only whole (§294):
     downloaded, decoded at the stream's rate, cut to the episode's true
     length and handed over as one buffer - what `playStored` plays. A
     failure before that buffer streams the episode instead, as a link that
     will not play does. */
  function playWhole(body, deliver, myToken, ctl, arriving, stage) {
    return fetch(body.link, { signal: ctl.signal }).then(function (file) {
      if (!file.ok) throw new Error("The kept audio answered " + file.status + ".");
      return file.arrayBuffer();
    }).then(function (bytes) {
      if (myToken !== token) return null;
      // Whole, so the bytes have arrived only once all of them have.
      stage("arriving");
      return decodeWhole(bytes, sampleRate);
    }).then(function (buf) {
      if (!buf || myToken !== token) return;
      var f32 = buf.getChannelData(0);
      // The true length is in the stream's samples; a browser that decoded
      // at another rate holds proportionally more or fewer.
      var rate = buf.sampleRate || sampleRate;
      var frames = Math.round((Number(body.frames) || 0) * rate / sampleRate);
      var n = frames > 0 ? Math.min(f32.length, frames) : f32.length;
      if (!n) throw new Error("The kept audio was empty.");
      var out = new Int16Array(n);
      for (var i = 0; i < n; i++) {
        var v = f32[i];
        out[i] = v >= 1 ? 32767 : v <= -1 ? -32768 : Math.round(v * 32767);
      }
      // Decoded at the context's rate, which a browser may have refused.
      if (rate !== sampleRate) sampleRate = rate;
      deliver(out);
      streamDone = true;
    });
  }

  /* An Ogg Opus file, read as it arrives, as "fam-opus v1": its pages are
     split into packets (a packet may span pages), the two header packets are
     read - OpusHead's pre-skip - and dropped, and each audio packet is framed
     with its u16 length; the end marker carries `frames`, the episode's true
     length, which the file itself does not state exactly. Resolves once the
     header is read, with { preskip, reader }. */
  function oggOpus(source, frames) {
    var buf = new Uint8Array(0);
    var parts = [];
    var queue = [];
    var heads = 0;
    var preskip = 0;
    var ended = false;
    var marked = false;

    function take(bytes) {
      var merged = new Uint8Array(buf.length + bytes.length);
      merged.set(buf, 0); merged.set(bytes, buf.length);
      buf = merged;
    }
    function emit(packet) {
      if (heads === 0) {
        if (String.fromCharCode.apply(null, packet.subarray(0, 8)) !== "OpusHead") {
          throw new Error("The kept audio is not Opus.");
        }
        preskip = packet[10] | (packet[11] << 8);
        heads = 1;
      } else if (heads === 1) {
        heads = 2;   // OpusTags: nothing the player needs
      } else if (packet.length) {
        queue.push(packet);
      }
    }
    function parse() {
      var pos = 0;
      while (buf.length - pos >= 27) {
        if (buf[pos] !== 0x4f || buf[pos + 1] !== 0x67 || buf[pos + 2] !== 0x67 ||
            buf[pos + 3] !== 0x53) throw new Error("The kept audio is not an Ogg file.");
        var count = buf[pos + 26];
        if (buf.length - pos < 27 + count) break;
        var size = 0;
        for (var i = 0; i < count; i++) size += buf[pos + 27 + i];
        if (buf.length - pos < 27 + count + size) break;
        var at = pos + 27 + count;
        for (var j = 0; j < count; j++) {
          var len = buf[pos + 27 + j];
          parts.push(buf.slice(at, at + len));
          at += len;
          if (len < 255) {
            var total = 0;
            parts.forEach(function (p) { total += p.length; });
            var packet = new Uint8Array(total);
            var k = 0;
            parts.forEach(function (p) { packet.set(p, k); k += p.length; });
            parts = [];
            emit(packet);
          }
        }
        pos = at;
      }
      buf = buf.slice(pos);
    }
    function framed() {
      var total = 0;
      queue.forEach(function (p) { total += 2 + p.length; });
      var out = new Uint8Array(total);
      var at = 0;
      queue.forEach(function (p) {
        out[at] = p.length >> 8; out[at + 1] = p.length & 255;
        out.set(p, at + 2);
        at += 2 + p.length;
      });
      queue = [];
      return out;
    }
    function read() {
      if (queue.length) return Promise.resolve({ done: false, value: framed() });
      if (ended) {
        if (marked || !frames) return Promise.resolve({ done: true });
        marked = true;
        return Promise.resolve({ done: false, value: new Uint8Array([0, 0,
          (frames >>> 24) & 255, (frames >>> 16) & 255, (frames >>> 8) & 255, frames & 255]) });
      }
      return source.read().then(function (r) {
        if (r.done) ended = true; else { take(r.value); parse(); }
        return read();
      });
    }
    function open() {
      if (heads >= 2) return Promise.resolve({ preskip: preskip, reader: { read: read } });
      return source.read().then(function (r) {
        if (r.done) throw new Error("The kept audio ended before it began.");
        take(r.value);
        parse();
        return open();
      });
    }
    return open();
  }

  /* Play from samples this device already holds, rather than from the network.
     What a downloaded episode is: the same Int16 buffer the streaming path
     builds, handed over whole instead of arriving in pieces. Everything below
     the buffer - the cursor, the scheduler, seek, rate - is untouched, which is
     why offline playback cannot drift from online playback. */
  function playStored(samples, rate, h) {
    handlers = h || {};
    stop();
    var myToken = ++token;
    active = true;
    freshLog("played from this device");
    holdMediaChannel();

    ctx = new (window.AudioContext || window.webkitAudioContext)();
    watchContext(ctx, myToken);
    timer = setInterval(tick, 80);
    resetStretch(0);
    sampleRate = Number(rate) || 22050;
    keepable = false;       // already on the device; nothing to keep again
    episodeId = "";
    pcm = samples;
    totalSamples = samples.length;
    streamDone = true;   // there is no more coming; it is all already here

    ctx.resume().then(function () {
      if (myToken !== token) return;
      phase = "playing";
      playHead = ctx.currentTime;
      tick();
      if (handlers.onFirstAudio) handlers.onFirstAudio();
    }).catch(function (err) {
      if (myToken !== token) return;
      active = false;
      if (handlers.onError) handlers.onError(err);
    });
  }

  /* Stream an episode and hand back everything that arrived, for storing.
     Deliberately a separate entry point from `play`: downloading and
     listening are different acts, and a listener who taps download is not
     asking to hear it now. */
  function fetchAll(url, onProgress) {
    return fetch(url).then(function (res) {
      if (!res.ok) throw new Error("Could not fetch that episode.");
      var rate = Number(res.headers.get("X-Sample-Rate")) || 22050;
      var reader = res.body.getReader();
      var chunks = [];
      var total = 0;
      function pump() {
        return reader.read().then(function (r) {
          if (r.done) return;
          chunks.push(r.value);
          total += r.value.length;
          if (onProgress) onProgress(total);
          return pump();
        });
      }
      return pump().then(function () {
        var bytes = new Uint8Array(total);
        var at = 0;
        chunks.forEach(function (c) { bytes.set(c, at); at += c.length; });
        // Trim an odd trailing byte: a 16-bit sample cannot be half stored.
        var usable = bytes.length - (bytes.length % 2);
        return { rate: rate, samples: new Int16Array(
          bytes.buffer.slice(0, usable)) };
      });
    });
  }

  function pause() {
    if (ctx && !wantPaused) note("paused at " + secs(positionSamples()));
    wantPaused = true;
    if (ctx && ctx.state === "running") ctx.suspend();
    releaseMediaChannel();
  }
  function resume() {
    if (ctx && wantPaused) note("resumed at " + secs(positionSamples()));
    wantPaused = false;
    // "interrupted" too (Safari): a context the system stopped, not us.
    if (ctx && ctx.state !== "running" && ctx.state !== "closed") {
      holdMediaChannel();
      var asked = ctx.resume();
      if (asked && asked.catch) asked.catch(function () {});
    }
  }
  function isPaused() { return !!ctx && ctx.state === "suspended"; }

  function stop() { token++; reset(); releaseMediaChannel(); }

  /* The furthest point that can be played right now. Once the whole episode
     has arrived that is its end; while it is still streaming, stop short so
     there is always audio left to keep playing. */
  function seekLimit() {
    var have = totalSamples / sampleRate;
    return streamDone ? have : Math.max(0, have - TAIL_MARGIN);
  }

  function seek(seconds) {
    if (!ctx || !totalSamples) return 0;
    var target = Math.max(0, Math.min(seconds, seekLimit()));
    rescheduleFrom(target * sampleRate);
    return cursor / sampleRate;
  }

  function skip(seconds) {
    if (!ctx || !totalSamples) return 0;
    return seek(positionSamples() / sampleRate + seconds);
  }

  function setRate(multiplier) {
    multiplier = Math.max(0.5, Math.min(3, Number(multiplier) || 1));
    if (!ctx) { rate = multiplier; return; }
    var here = positionSamples();
    rate = multiplier;
    rescheduleFrom(here);
  }

  /* Speed with the voice left alone, or speed the cheap way. On by default.
     Kept switchable rather than assumed: WSOLA is a very good approximation
     and not a free one, and a listener who prefers the resampled sound - or a
     device that cannot keep up with it - has somewhere to go. */
  function setPitchLock(on) {
    var want = !!on;
    if (want === pitchLock) return;
    pitchLock = want;
    if (!ctx) return;
    rescheduleFrom(positionSamples());
  }

  return {
    play: play,
    // Offline playback, from samples already on this device.
    playStored: playStored,
    fetchAll: fetchAll,
    pause: pause,
    resume: resume,
    isPaused: isPaused,
    stop: stop,
    skip: skip,
    seek: seek,
    setRate: setRate,
    // Speed without changing the pitch of the voice. On by default.
    setPitchLock: setPitchLock,
    isPitchLocked: function () { return pitchLock; },
    // How far the listener may currently skip to, in seconds.
    seekLimit: seekLimit,
    getRate: function () { return rate; },
    position: function () { return positionSamples() / sampleRate; },
    // Seconds of audio received so far. Grows while the episode streams.
    duration: function () { return totalSamples / sampleRate; },
    isActive: function () { return active; },
    // True once the whole episode has been received.
    isComplete: function () { return streamDone; },
    // The whole episode as received, once it has all arrived - what the
    // offline shelf keeps on this device (27/09 packet). A copy, so the
    // stored samples cannot change under the player or the other way round.
    // Null until the stream is done: half an episode is never kept.
    // Only when the server marked the stream keepable: a production voice,
    // never a placeholder tone. `stream` says which play it was, so a caller
    // watching one episode never keeps another's audio.
    whole: function () {
      if (!streamDone || !pcm || !totalSamples || !keepable) return null;
      return { rate: sampleRate, samples: pcm.slice(0, totalSamples), stream: token };
    },
    // Which play is current; bumped by every play, playStored and stop.
    stream: function () { return token; },
    // Which episode the current stream is (§173), as the server named it -
    // what the listening history keeps so a row replays exactly this one.
    // "" before the response, for an attachment, and for a device replay.
    episode: function () { return episodeId; },
    // What playback did, timestamped (§685): sent with Report a problem.
    playbackLog: playbackLog,
  };
})();
