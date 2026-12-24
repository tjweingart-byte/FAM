# FAM agent rule books

One file per agent, plus `every-agent.md`, which every agent also follows.
Each is written in plain English: the rules an agent **must follow and cannot
break**.

**These files are version 1** (written 2026-10-28, signed by the owner
2026-10-30, PROBLEMS.md §352), except `mclovin.md`, version 4 (manifest
version 11, signed 2026-12-23, §991; v3 was §443), and the later signed changes to `nando.md` (§392) and
`consuela.md` (§412), `nando.md` again (§505), the journalism
playbook's v2 (Part 3's story shapes, manifest version 8, §534), and
`egan.md`, a new agent's (manifest version 9, signed 2026-11-13, §583), and
`hermione.md`, another's (manifest version 10, signed 2026-11-30, §708). The owner
keeps the
governing copies **outside Claude**, where no session and no agent can change
them. When a held copy and anything in this repository disagree, the held
copy wins and the repository is corrected. An agent reads its rule book; it
never edits one.

**Once agents run, these files are locked.** Each runs only while its hash
matches `MANIFEST.json`, signed with a key only the owner holds; a changed
or unsigned rule book holds its agent, and a test fails before it can ship.
To change one, the owner edits it and signs a new manifest - nothing else
can. How it works: `docs/FAM_AGENTS.md`, Shared rules, Locked rule books.

A session preparing a signing writes the manifest as `MANIFEST.pending.json`,
which the lock ignores, so the repository stays green while it waits; the
owner signs it as `MANIFEST.json` and uploads that, its `.sig` and (for a new
key) `owner.pub` in one commit, and the session then deletes the pending
file (PROBLEMS.md §352).

| Agent | Name | Rule book |
|---|---|---|
| Every agent | - | [every-agent.md](every-agent.md) |
| Overlord | Netenyahu | [netenyahu.md](netenyahu.md) |
| Contextualizer | C3P0 | [c3p0.md](c3p0.md) |
| Editor in chief | Shakespeare | [shakespeare.md](shakespeare.md) |
| Script supervisor | Mclovin | [mclovin.md](mclovin.md) |
| Housekeeper | Consuela | [consuela.md](consuela.md) |
| Retriever | Sonic | [sonic.md](sonic.md) |
| IT guy | Keith Wong | [keith.md](keith.md) |
| Categorizer | Nando | [nando.md](nando.md) |
| Outreach | Egan | [egan.md](egan.md) |
| Pronunciation | Hermione | [hermione.md](hermione.md) |

The reasoning behind each rule is in `docs/FAM_AGENTS.md`; these files hold
only the rules.
