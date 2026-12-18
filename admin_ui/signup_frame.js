/* The admin sign-up walkthrough's frame script (PROBLEMS.md §722,
   `signup_walkthrough.py`).

   Put in front of the real waitlist page or the real app by the admin-only
   route `/admin/signup/frame/{page}`, and nowhere else: a listener's page is
   the same file without it. It does three things.

   1. **Nothing leaves.** Every call the page makes to `/api/` is answered
      here, in the browser, by a small pretend server with sample data: no
      account is made, nobody joins the waitlist, no email or text is sent,
      no preference is saved and no event is logged. The one request let out
      is a read - the Made for you tiles the follow screen previews - and it
      goes to the admin-only `/api/admin/signup/preview`. The page's
      localStorage and sessionStorage are kept in memory, so walking the
      first run leaves the admin's own app exactly as it was, and no service
      worker is registered.
   2. **Any step, directly.** `FAMWalkthrough.go(step)` puts the page on that
      step the way the flow would: the screens push as they do for a member.
      Submitting a form moves on as the real flow would; anything that would
      leave the page (Open FAM, Sign Up) asks the admin page to change step.
   3. **Says what it held back.** Each write it answered itself is reported
      to the admin page, which shows the count.
*/
(function () {
  "use strict";
  var W = window.FAM_WALKTHROUGH;
  if (!W) return;
  var PAGE = W.page, S = W.sample || {}, DATA = W.data || {};

  function tell(msg) {
    msg.famWalkthrough = true;
    try { if (window.parent && window.parent !== window) window.parent.postMessage(msg, location.origin); }
    catch (e) {}
  }

  // ---- 1. Storage in memory, never the admin's own --------------------------
  function memoryStorage(seed) {
    var map = Object.create(null);
    Object.keys(seed || {}).forEach(function (k) { map[k] = String(seed[k]); });
    var api = {
      getItem: function (k) { k = String(k); return k in map ? map[k] : null; },
      setItem: function (k, v) { map[String(k)] = String(v); },
      removeItem: function (k) { delete map[String(k)]; },
      clear: function () { map = Object.create(null); },
      key: function (i) { return Object.keys(map)[i] || null; }
    };
    Object.defineProperty(api, "length", { get: function () { return Object.keys(map).length; } });
    return api;
  }
  var seed = {};
  if (W.theme === "dark") seed["fam.theme"] = "dark";
  try { Object.defineProperty(window, "localStorage", { value: memoryStorage(seed), configurable: true }); } catch (e) {}
  try { Object.defineProperty(window, "sessionStorage", { value: memoryStorage({}), configurable: true }); } catch (e) {}

  // ---- No service worker, no beacons ---------------------------------------
  try {
    if (navigator.serviceWorker) {
      navigator.serviceWorker.register = function () { return Promise.reject(new Error("walkthrough")); };
    }
  } catch (e) {}
  try { navigator.sendBeacon = function () { return true; }; } catch (e) {}

  // ---- Reduce motion, when the admin page asks for it ----------------------
  // The page reads the setting two ways: `matchMedia` in script and
  // `@media (prefers-reduced-motion)` in its CSS. Both are answered "reduce".
  if (W.reduceMotion) {
    var realMatch = window.matchMedia ? window.matchMedia.bind(window) : null;
    window.matchMedia = function (q) {
      var s = String(q || "");
      if (/prefers-reduced-motion/.test(s)) {
        var yes = /reduce/.test(s) && !/no-preference/.test(s);
        return { matches: yes, media: s, onchange: null,
                 addListener: function () {}, removeListener: function () {},
                 addEventListener: function () {}, removeEventListener: function () {},
                 dispatchEvent: function () { return false; } };
      }
      return realMatch ? realMatch(q) : { matches: false, media: s, addListener: function () {}, removeListener: function () {} };
    };
    var flipRules = function () {
      Array.prototype.forEach.call(document.styleSheets, function (sheet) {
        var rules;
        try { rules = sheet.cssRules; } catch (e) { return; }
        Array.prototype.forEach.call(rules || [], function (r) {
          if (!r.media || !/prefers-reduced-motion/.test(r.media.mediaText)) return;
          var text = r.media.mediaText;
          var reduce = /reduce/.test(text) && !/no-preference/.test(text);
          try {
            r.media.mediaText = (reduce ? text.replace(/\(\s*prefers-reduced-motion\s*:\s*reduce\s*\)/g, "all")
                                        : text.replace(/\(\s*prefers-reduced-motion\s*:\s*no-preference\s*\)/g, "not all"));
          } catch (e) {}
        });
      });
    };
    document.addEventListener("DOMContentLoaded", flipRules);
  }

  // ---- The pretend server ---------------------------------------------------
  function reply(body, status) {
    return Promise.resolve(new Response(JSON.stringify(body == null ? {} : body), {
      status: status || 200, headers: { "Content-Type": "application/json" } }));
  }
  // An answer that never comes: used where the real page would leave for
  // another page on success, so the admin page changes step instead.
  function never() { return new Promise(function () {}); }
  function goStep(id) { tell({ type: "go", step: id }); return never(); }
  function parseBody(init) {
    if (!init || init.body == null) return {};
    if (typeof init.body === "string") { try { return JSON.parse(init.body); } catch (e) { return {}; } }
    return {};
  }
  function clone(x) { return JSON.parse(JSON.stringify(x)); }

  var realFetch = window.fetch ? window.fetch.bind(window) : null;
  var held = 0;
  window.fetch = function (input, init) {
    var raw = typeof input === "string" ? input : (input && input.url) || String(input);
    var url;
    try { url = new URL(raw, location.href); } catch (e) { return realFetch(input, init); }
    if (url.origin !== location.origin || !/^\/api\//.test(url.pathname)) return realFetch(input, init);
    var method = String((init && init.method) || (input && input.method) || "GET").toUpperCase();
    var path = url.pathname.replace(/^\/api\/v\d+\//, "/api/");
    // The follow screen's preview is a read sent as a POST; it is asked of
    // the admin-only preview instead, so it is not counted as held back.
    if (method !== "GET" && method !== "HEAD" && path !== "/api/follow/preview") {
      held += 1;
      tell({ type: "held", method: method, path: path, count: held });
    }
    try {
      return (PAGE === "app" ? appServer : waitlistServer)(method, path, url.searchParams, parseBody(init));
    } catch (e) {
      return reply({ error: "The walkthrough could not answer " + path + "." }, 500);
    }
  };

  // ---- The waitlist page's server -------------------------------------------
  var wl = {
    status: W.step === "granted" ? "active" : "waitlisted",
    profile: { name: "", handle: "", avatar: "", topics: [], complete: false }
  };
  if (W.step === "status" || W.step === "granted") {
    wl.profile = { name: S.name, handle: S.handle, avatar: "", topics: [], complete: true };
  }
  function waitlistMe() {
    var p = S.place, cutoff = S.cutoff;
    return {
      name: wl.profile.name || "", status: wl.status, admin: false,
      place: p, total: S.total, cutoff: cutoff, places_until: Math.max(0, p - cutoff),
      in_next_batch: false, referral_link: "/waitlist?referralCode=SAMPLE",
      fam: [{ name: "Sample Friend", handle: "sample_friend", initials: "SF", waitlisted: true }],
      profile: wl.profile,
      details: { has_password: false, phone: "", birth_date: "", location: {} },
      free_month: { needed: 5, invites: 2, remaining: 3, earned: false }
    };
  }
  function waitlistServer(method, path, q, body) {
    if (method === "GET") {
      if (path === "/api/welcome") return reply(DATA.welcome || { episodes: [] });
      if (path === "/api/waitlist/me") return reply(waitlistMe());
      if (path === "/api/preferences") return reply(DATA.prefs || {});
      if (path === "/api/auth/reset") return reply({ available: true });
      if (path === "/api/auth/me") return reply({ authenticated: W.step !== "landing" && W.step !== "ambassador",
                                                   email: S.email, status: wl.status });
      if (/^\/api\/(people|friends)/.test(path)) return reply({ people: [] });
      return reply({});
    }
    if (path === "/api/waitlist/join") return goStep("status");
    if (path === "/api/ambassador") return goStep("profile");
    if (path === "/api/auth/login") return goStep("status");
    if (path === "/api/auth/reset/start") return reply({ message: "If that address has a FAM account, a code is on its way. (Walkthrough: nothing was sent.)" });
    if (path === "/api/auth/reset/finish") return goStep("status");
    if (path === "/api/auth/logout") return goStep("landing");
    if (path === "/api/account" && method === "DELETE") return goStep("landing");
    if (/^\/api\/(waitlist\/profile|me|preferences|profile)/.test(path)) {
      if (body && typeof body === "object") {
        ["name", "handle"].forEach(function (k) { if (body[k]) wl.profile[k] = body[k]; });
        if (wl.profile.name && wl.profile.handle) wl.profile.complete = true;
      }
      return reply(Object.assign({ ok: true }, waitlistMe()));
    }
    return reply({ ok: true });
  }

  // ---- The app's server -----------------------------------------------------
  var BEFORE_SIGN_IN = { welcome: 1, invite: 1, login: 1, "login-error": 1, "reset-email": 1,
                         "reset-code": 1, account: 1 };
  function guest() { return { user_id: "", email: "", authenticated: false }; }
  function member(passwordNeeded) {
    return { user_id: "walkthrough-sample", email: S.email, authenticated: true,
             status: "active", password_needed: !!passwordNeeded, activation_needed: true,
             ambassador: false, plan: "free" };
  }
  var app = {
    auth: BEFORE_SIGN_IN[W.step] ? guest() : member(false),
    prefs: { saved: true, interests: [], topics: [], topics_chosen: [], intro_done: false, location: {} },
    profile: { name: "", handle: "", avatar: "", topics: [] },
    activationDone: false
  };
  function appPrefs() {
    return Object.assign(clone(DATA.prefs || {}), clone(app.prefs),
                         { saved: !!app.auth.authenticated });
  }
  function appServer(method, path, q, body) {
    if (method === "GET") {
      switch (path) {
        case "/api/auth/me": return reply(app.auth);
        case "/api/auth/reset": return reply({ available: true });
        case "/api/preferences": return reply(appPrefs());
        case "/api/profile": return reply(app.profile);
        case "/api/account": return reply({ email: S.email, phone: "", display_name: "" });
        case "/api/welcome": return reply(DATA.welcome || { episodes: [] });
        // DailyFAM under the hand-off and the tour: drawn empty, never as a
        // failure - a member's rails are theirs, and none are made here.
        case "/api/myfam": return reply({ sections: [], taste_source: "startup", teams: [] });
        case "/api/follow/tree": return reply(DATA.tree || { worlds: [] });
        // The two doors (§735): texting is answered here, nothing is popular
        // (nothing is counted), and alerts can be asked.
        case "/api/follow/popular": return reply({ topics: [] });
        case "/api/push": return reply({ available: true, public_key: "", reason: "", subscribed: false,
                                          prefs: { daily: true, daily_at: "", moments: [] } });
        case "/api/consent": return reply({ terms: { accepted: true, version: 1, accepted_version: 1 } });
        case "/api/activation":
          return reply(Object.assign(clone(DATA.activation || {}), { needed: !app.activationDone }));
        case "/api/places/suggest":
          return reply({ places: [
            { city: "Springfield", region: "Illinois", country: "United States", label: "Springfield, Illinois, United States" },
            { city: "Springfield", region: "Missouri", country: "United States", label: "Springfield, Missouri, United States" }] });
      }
      // The invite door: the sample listener, with the tree's first subjects
      // standing in for what they follow.
      if (path.indexOf("/api/invite/") === 0) {
        var subs = ((DATA.tree && DATA.tree.worlds) || []).slice(0, 3).map(function (w) {
          return ((w.subtopics || [])[0] || {}).label; }).filter(Boolean);
        return reply({ name: S.name, handle: S.handle, avatar: "", code: "SAMPLE1", topics: subs });
      }
      return reply({});
    }
    switch (path) {
      case "/api/auth/login":
        if (/wrong/i.test(String(body.password || ""))) {
          return reply({ error: "That email and password do not match." }, 401);
        }
        // An empty password is somebody let in off the waitlist (§619):
        // signed in, and asked for a password first.
        app.auth = member(!body.password);
        return reply({ ok: true, email: S.email });
      case "/api/auth/signup":
        app.auth = member(false);
        return reply({ ok: true, email: S.email });
      case "/api/auth/reset/start":
        return reply({ message: "If that address has a FAM account, a code is on its way. (Walkthrough: nothing was sent.)" });
      case "/api/auth/reset/finish":
        app.auth = member(false);
        return reply({ ok: true });
      case "/api/auth/password/set":
        app.auth = member(false);
        return reply({ ok: true });
      case "/api/auth/logout":
        app.auth = guest();
        return reply({ ok: true });
      case "/api/preferences":
        Object.keys(body || {}).forEach(function (k) { app.prefs[k] = body[k]; });
        return reply(appPrefs());
      case "/api/me":
      case "/api/profile":
        Object.keys(body || {}).forEach(function (k) { app.profile[k] = body[k]; });
        return reply(app.profile);
      case "/api/activation":
        app.activationDone = true;
        app.auth.activation_needed = false;
        return reply(Object.assign(clone(DATA.activation || {}), { needed: false, ok: true }));
      case "/api/follow/preview":
        // The one read let out: the tiles these choices lead with, composed
        // in code by the server, admin-only, nothing written.
        var params = new URLSearchParams();
        (body.interests || []).forEach(function (t) { params.append("interests", t); });
        (body.topics || []).forEach(function (t) { params.append("topics", t); });
        return realFetch("/api/admin/signup/preview?" + params.toString(), { credentials: "same-origin" })
          .then(function (r) { return r.ok ? r : reply({ topics: [] }); })
          .catch(function () { return reply({ topics: [] }); });
    }
    return reply({ ok: true });
  }

  // ---- Leaving the page: the admin page changes step instead ---------------
  // Capture phase, so the page's own handler never runs.
  document.addEventListener("click", function (ev) {
    var t = ev.target && ev.target.closest ? ev.target : null;
    if (!t) return;
    var stop = function (step, note) {
      ev.preventDefault(); ev.stopPropagation();
      if (note) noteSample(t, note);
      if (step) tell({ type: "go", step: step });
    };
    if (PAGE === "waitlist") {
      if (t.closest("#grantedCard .cta")) return stop("profile");
      if (t.closest("#adminNote a")) return stop("welcome");
      if (t.closest("#sampleCard")) return stop("", "Playing is off in the walkthrough.");
    } else {
      if (t.closest("#wsCard")) return stop("", "Playing is off in the walkthrough.");
    }
    var a = t.closest("a[href]");
    if (a && !a.target && /^\/(app|waitlist)?(\/|\?|$)/.test(a.getAttribute("href") || "")) {
      stop(/^\/waitlist/.test(a.getAttribute("href")) ? "landing" : "welcome");
    }
  }, true);
  document.addEventListener("keydown", function (ev) {
    if (ev.key !== "Enter" && ev.key !== " ") return;
    var t = ev.target;
    if (t && (t.id === "wsCard" || t.id === "sampleCard")) {
      ev.preventDefault(); ev.stopPropagation();
      noteSample(t, "Playing is off in the walkthrough.");
    }
  }, true);
  function noteSample(t, words) {
    var note = document.getElementById(PAGE === "app" ? "wsNote" : "sampleNote");
    if (note) note.textContent = words;
  }

  // ---- The waitlist page: which page, before its script reads the path -----
  if (PAGE === "waitlist") {
    var onStatus = W.step === "status" || W.step === "granted";
    try {
      history.replaceState(null, "", onStatus ? "/waitlist/me" : "/waitlist");
    } catch (e) {}
    document.addEventListener("DOMContentLoaded", function () {
      if (W.step === "ambassador") {
        var open = document.getElementById("ambOpen");
        if (open) setTimeout(function () { open.click(); }, 400);
      }
      if (W.step === "landing" || W.step === "ambassador") {
        var email = document.getElementById("email");
        if (email) email.value = S.email;
      }
      tell({ type: "at", step: W.step, page: PAGE });
    });
    window.FAMWalkthrough = { page: PAGE, ready: true,
      go: function () { return false; } };   // the admin page reloads for a waitlist step
    return;
  }

  // ---- The app: drive the real screens ------------------------------------
  function $(id) { return document.getElementById(id); }
  function val(id, v) { var el = $(id); if (el) { el.value = v; try { el.dispatchEvent(new Event("input")); } catch (e) {} } }
  function closeOverlays() {
    try { if (window.Tour && Tour.on && Tour.on()) Tour.skip(); } catch (e) {}
    var act = $("actOverlay") || document.querySelector(".act-overlay.active");
    if (act) act.classList.remove("active");
    Array.prototype.forEach.call(document.querySelectorAll(".modal-overlay.active, .overlay.active"), function (o) {
      o.classList.remove("active");
    });
  }
  function resetFirstRun() {
    try { forgetLocalPrefs(); } catch (e) {}
    // An invite step's code is not the next step's (§735).
    try { sessionStorage.removeItem("fam.invite"); } catch (e) {}
    window.followPage = 1;
    window.introSelection = [];
    window.chosenTopics = [];
    window.followOpen = {};
    window.profileNow = {};
    app.prefs = { saved: true, interests: [], topics: [], topics_chosen: [], intro_done: false, location: {} };
    app.profile = { name: "", handle: "", avatar: "", topics: [] };
    app.activationDone = false;
  }
  function signedIn(passwordNeeded) {
    app.auth = member(passwordNeeded);
    window.AUTH = clone(app.auth);
  }
  function signedOut() {
    app.auth = guest();
    window.AUTH = guest();
  }
  function pickSampleTopics() {
    var worlds = ((DATA.tree && DATA.tree.worlds) || []).slice(0, 2);
    window.introSelection = worlds.map(function (w) { return w.id; });
  }
  function openLogin() {
    signedOut();
    openAuth("login");
    val("authEmail", S.email);
  }

  var GO = {
    "welcome": function () {
      signedOut(); resetFirstRun();
      Onboarding.door({ quiet: true });
    },
    "invite": function () {
      signedOut(); resetFirstRun();
      try { sessionStorage.setItem("fam.invite", "SAMPLE1"); } catch (e) {}
      Onboarding.door({ quiet: true });
    },
    "login": function () { openLogin(); },
    "login-error": function () {
      openLogin();
      val("authPassword", "wrong-password");
      submitAuthForm();
    },
    "reset-email": function () {
      openLogin();
      setTimeout(function () { openReset(); val("resetEmail", S.email); }, 60);
    },
    "reset-code": function () {
      openLogin();
      setTimeout(function () { openReset(); val("resetEmail", S.email); sendResetCode(); }, 60);
    },
    "account": function () {
      signedOut(); resetFirstRun();
      Onboarding.showStep("fresh", "account");
    },
    "profile": function () {
      resetFirstRun(); signedIn(false);
      loadPrefChoices().then(function () { Onboarding.showStep("member", "profile"); });
    },
    "topics": function () {
      resetFirstRun(); signedIn(false);
      loadPrefChoices().then(function () { Onboarding.showStep("member", "topics"); });
    },
    // Free ears and alerts, opened from dailyFAM's card (§950).
    "times-card": function () {
      signedIn(false);
      app.activationDone = true; window.AUTH.activation_needed = false;
      try { saveLocalPrefs({ entry: "done", intro: "done" }); } catch (e) {}
      openMyFamTab();
      TimesCard.owe(); TimesCard.heard();
    },
    "moments": function () {
      resetFirstRun(); signedIn(false);
      loadPrefChoices().then(function () { Onboarding.showStep("times", "moments"); });
    },
    "alerts": function () {
      resetFirstRun(); signedIn(false);
      loadPrefChoices().then(function () { Onboarding.showStep("times", "alerts"); });
    },
    "handoff": function () {
      resetFirstRun(); signedIn(false);
      loadPrefChoices().then(function () {
        // A beat on the last step - topics, one picked - then Continue as a
        // member would press it: the real arrival into dailyFAM.
        Onboarding.showStep("member", "topics").then(function () {
          setTimeout(function () {
            var row = document.querySelector("#obList .ob-row");
            if (row) Onboarding.toggle(row);
            setTimeout(function () { Onboarding.primary(); }, 400);
          }, 900);
        });
      });
    },
    "activation": function () {
      signedIn(false);
      app.activationDone = false;
      try { saveLocalPrefs({ entry: "done", intro: "done" }); } catch (e) {}
      openMyFamTab();
      loadActivation().then(function (d) { if (d) openActivation(false); });
    },
    "tour": function () {
      signedIn(false);
      app.activationDone = true; window.AUTH.activation_needed = false;
      try { saveLocalPrefs({ entry: "done", intro: "done" }); } catch (e) {}
      openMyFamTab();
      setTimeout(function () { try { Tour.start(); } catch (e) {} }, 300);
    }
  };

  // What the admin page highlights as the member moves through the flow on
  // their own - the real screens, not the step list, decide.
  function stepFor(screen) {
    if (screen === "ob" && window.Onboarding) {
      var st = Onboarding.state();
      if (st.at < 0) return st.flow === "invite" ? "invite" : "welcome";
      var name = st.steps[st.at];
      return name;
    }
    if (screen === "auth") {
      var reset = $("authReset");
      if (reset && !reset.hidden) return ($("resetStep2") && !$("resetStep2").hidden) ? "reset-code" : "reset-email";
      return ($("authError") && !$("authError").hidden) ? "login-error" : "login";
    }
    if (screen === "password-first") return "password-first";
    return "";
  }

  // While a step is being put up, the screens it passes through are not
  // the member moving on: only a change after it has settled is followed.
  var current = W.step, drivenUntil = 0;
  window.FAMWalkthrough = {
    page: PAGE, ready: false,
    go: function (id) {
      if (!GO[id]) return false;
      current = id;
      drivenUntil = Date.now() + 1500;
      closeOverlays();
      GO[id]();
      return true;
    }
  };

  window.addEventListener("load", function () {
    // Wraps Sign Up (which goes to the waitlist) and the screen changes, so
    // the admin page follows the flow.
    var realOpenAuth = window.openAuth;
    if (realOpenAuth) {
      window.openAuth = function (mode) {
        if (mode === "signup") { tell({ type: "go", step: "landing" }); return; }
        return realOpenAuth.apply(this, arguments);
      };
    }
    var realShow = window.showScreen;
    if (realShow) {
      window.showScreen = function (id) {
        var out = realShow.apply(this, arguments);
        setTimeout(function () {
          var at = stepFor(id);
          if (Date.now() < drivenUntil) return;
          if (at && at !== current) { current = at; tell({ type: "at", step: at, page: PAGE, followed: true }); }
        }, 0);
        return out;
      };
    }
    // The door's steps change inside one screen (§735): followed as the
    // stage changes page.
    var stage = document.getElementById("obStage");
    if (stage && window.MutationObserver) {
      new MutationObserver(function () {
        if (Date.now() < drivenUntil) return;
        var at = stepFor("ob");
        if (at && at !== current) { current = at; tell({ type: "at", step: at, page: PAGE, followed: true }); }
      }).observe(stage, { childList: true });
    }
    // The opening intro plays first; the step is put up under it.
    var tries = 0;
    (function whenBooted() {
      tries += 1;
      var booted = document.querySelector(".screen.active");
      if (!booted && tries < 100) { setTimeout(whenBooted, 50); return; }
      window.FAMWalkthrough.ready = true;
      if (W.step !== "welcome") window.FAMWalkthrough.go(W.step);
      tell({ type: "at", step: W.step, page: PAGE });
    })();
  });
})();
