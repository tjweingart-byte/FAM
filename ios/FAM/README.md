# FAM for iOS

The native app (`IOS_APP.md` stage 4): a client of the same API the web uses,
built on the player that passed the lock-screen spike (`ios/FAMSpike`,
PROBLEMS.md §537).

*As of 2026-12-31 (PROBLEMS.md through §1041): build 33, still open (below); the
last full audit of Main is its own (§1041). Deploy the server before a build
reaches testers.*

## Build 33, open

Not uploaded. `Main` to `e7463ac` is read against the Swift (PROBLEMS.md §1041);
other changes are still on their way into it. **To finish it:**

1. Read what `Main` has taken since `e7463ac` against the Swift, as §1041 did:
   `git diff e7463ac origin/Main -- static/index.html app.py ios`.
2. If a route or a decoded shape changed, recut the contract. The number stays 33
   until it has been uploaded:

   ```bash
   python tools/cut_release.py --platform ios --version 1.0.0 --build 33 --source ios/FAM/FAM --force
   ```

   Then the registry's `notes`, §1041's table, and take this section out.
3. Deploy the server, then archive and upload (the owner).

**Stage 1 (§538, the first build):** sign in / make an account (terms ticked, §228), the
waitlist's waiting screen with today's samples, **DailyFAM** (the rails, a
tap plays), **Search** (1-5 minutes, the AI question asked first), the
player (picture, draggable bar over what has arrived, ±15 s, lock screen),
the mini player, and **You** (privacy and safety, sign out, delete account).

**Finishing touches for TestFlight:** offline listening (`Offline.swift`:
episodes whose whole stream arrived are kept on the phone, as the web's
`OfflineShelf`, and DailyFAM's last page with them), the web's motion
(`Motion.swift`: the button squeeze, the tab nudge, rails arriving), the
largest text sizes, and the App Store checklist (PARITY.md's last table).

Everything since (myFAM §540, the social screens, Playlists | Explore, the
two doors, the matchup and stock pages, the table demo and the rest) is listed, row by row against the web app, in
[`PARITY.md`](PARITY.md). Update it in the same change that moves a row.

**Status: written on Linux, compiled on a Mac** - by the iOS workflow in CI
on every change, and by the owner for each upload.
`tests/test_ios_app_contract.py` checks in CI that every request routes,
every decoded field is sent, and the waitlist still lets the samples through.

## Build it

```bash
cd ios/FAM && xcodegen && open FAM.xcodeproj
```

Signing & Capabilities: Team **Apali, LLC**. Product > Run with the iPhone
plugged in. The bundle id is `net.familiarize.fam`, the same as the spike,
so it **replaces the spike** on the phone. Version 1.0.0, build 33
(`CURRENT_PROJECT_VERSION` in `project.yml`); iOS 17.0 and later, iPhone
only. Raise the build number before every TestFlight upload.

Before each TestFlight upload: raise `CURRENT_PROJECT_VERSION`, run
`xcodegen` again (new Swift files are picked up from `FAM/`), Product >
Archive. Record the build in `releases/registry.json`, recutting the contract
with `tools/cut_release.py --platform ios` when a route or a decoded shape
changed (`old-clients`). The privacy manifest's collected data types must match the App
Privacy answers in App Store Connect (APP_STORE.md Part C).
