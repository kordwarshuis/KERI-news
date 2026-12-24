# Archive

One JSON snapshot per update run, written by `python -m kerinews collect` and committed by the GitHub Actions workflow.

- `runs/YYYY/<run-id>.json`: the run. The run id is the end of its window in UTC, e.g. `2026-12-24T0623Z`. It contains:
  - `window` (`since`, `until`)
  - `items`: everything new, with sections, category, matched terms and AI summaries
  - `github`: per-repository activity
  - `upcoming_meetings`
  - `security_context`
  - `digest`: the AI digest, or `null`
  - `sources`: the status of every source
- `state.json`:
  - the time of the last run, which is where the next window starts
  - `watermarks`: per source (and per feed, as `source|feed-url`), the end of its last successful run, so a source that failed catches up next time
  - the ids of items already shown, so nothing is repeated
  - `undo`: for the last 12 runs, the time, run count and watermarks from before that run, so that removing the most recent run (`python -m kerinews remove <run-id>`, or the *Remove a run* workflow) rewinds the state

Raw page texts and Discord messages are never written here. Deleting `state.json` makes the next run start fresh: it looks back over the initial window and may show earlier items again. `python -m kerinews remove all` deletes every run and resets the state.
