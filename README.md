# KERI News

A dashboard of what happened around [KERI](https://keri.foundation) (Key Event Receipt Infrastructure): code, specifications, meetings, community, Trust over IP, SEDI, companies building on KERI, podcasts, interviews, blogs and press coverage.

**Live site:** <https://kordwarshuis.github.io/KERI-news/>

Every update run covers the period since the previous run. Each run is archived as a JSON snapshot, and the whole archive is published as a static GitHub Pages site by a GitHub Actions workflow.

## What the dashboard answers

| Section | Question | Sources |
|---|---|---|
| GitHub | What happened in the relevant KERI GitHub repos? | All public repos of `WebOfTrust`, `keri-foundation` and `healthKERI`; the KERI-related repos of `trustoverip`, `GLEIF-IT` and `provenant-dev`; other repos with KERI topics (GitHub REST + GraphQL) |
| Meetings | What happened in the meetings? | Trust over IP Confluence meeting notes (KSWG and task forces, and other groups' notes that mention KERI); KERI Foundation meeting schedule |
| KERI Foundation community | What happened in the community? | [KERI-foundation-meetings](https://github.com/keri-foundation/KERI-foundation-meetings), keri.foundation and kericonf.com feeds, KERI Foundation repos, optional Discord stats |
| Trust over IP | What happened at ToIP in relation to KERI? | ToIP blog, ToIP Confluence pages that mention KERI, `trustoverip` KERI repos |
| SEDI | What happened with SEDI and KERI? | News searches and Confluence pages mentioning State-Endorsed Digital Identity |
| Business news | What happened at companies that build on KERI? | Google News and Bing News searches per company, company blogs, and any other item that names a followed company (except meeting notes and repos) |
| Standards | What changed in KERI standards drafts? | IETF Datatracker (`draft-ssmith-*`) |
| Podcasts / Interviews / Videos | Are there new podcasts, interviews or talks? | Apple Podcasts search, feeds, optional YouTube Data API; anything mentioning an interview is cross-posted |
| Blog posts | Are there new relevant blog posts? | Foundation, company and Medium tag feeds |
| Security & identity news | Is KERI mentioned in important security and identity news? | Security and identity press feeds, scanned for KERI mentions; stories without a mention are shown as context with themes |
| Mainstream news | Was KERI in the mainstream news? | Google News and Bing News searches, matched against a list of mainstream outlets |
| Other coverage | Where else was KERI mentioned? | Trade press, LinkedIn posts indexed by Google News or Bing News, and Hacker News |

Every item is also labelled **Technical** (specs, protocol, research, standards, and the code and software that implement them) or **Organisational** (foundation, governance, community, events, adoption, policy, press). The dashboard can be filtered by these categories and searched.

## How it works

```
config/sources.yaml   every source, search query, keyword and section (edit this, not the code)
kerinews/collectors/  one module per kind of source; all produce the same Item records
kerinews/collect.py   runs the collectors in parallel, merges duplicates, skips already-seen items, adds AI summaries
kerinews/render.py    renders the archive into dist/ with the Jinja templates in templates/
archive/              runs/YYYY/<run-id>.json snapshots + state.json (committed by the workflow)
dist/                 the generated GitHub Pages site (not committed)
```

- **Window:** a run covers the time since the previous run (`archive/state.json`). The first run looks back 30 days, and long gaps are capped at 120 days (`window` in the config).
- **Failed sources catch up:** every source, and every single feed, keeps its own watermark that only moves forward when it succeeds. If the YouTube feed is down this week, next week's run fetches both weeks.
- **Late-indexed items:** news searches and podcast directories often list items hours or days after their publication date. Item searches therefore overlap the previous run by 7 days (`lookback_days`); items already shown are skipped. GitHub counts and the security-press statistics use the exact period.
- **No repeats:** item ids are remembered for 400 days, so an item appears in only one run. Confluence pages reappear when they get a new version.
- **Relevance:** a text counts as KERI-related when it contains a strong term (e.g. *Key Event Receipt Infrastructure*, *vLEI*, *keripy*, *did:webs*) or the case-sensitive word *KERI* plus a context word such as *identity* or *cryptographic*. Names like *Keri Russell* are excluded. Each item shows the terms it matched.
- **Companies:** `business.companies` in the config lists the companies followed (healthKERI, Provenant, Veridian, Tessera Defense Systems, the vLEI issuers, ...), taken from the KERI Foundation's [industry collaborations](https://keri.foundation/collaborations/industry-collaborations/) page and GLEIF's list of vLEI issuers. A company search result is kept even without a KERI mention, but only in Business news. Many names are shared with other firms (Provenant, Veridian, Tessera, Nuggets), so a result must name the company together with a `context` term, and `exclude` patterns drop known lookalikes. To follow a new company, add an entry with its `name`, `url`, and optionally `match`, `search`, `context` and `exclude`.
- **AI (optional):** with an API key for any OpenAI-compatible chat-completions API (OpenAI, Microsoft Foundry / Azure OpenAI, OpenRouter, Mistral, Groq, ...) the run gets a digest per category with links to its sources, summaries of meeting notes (summary, decisions, action items) and better category labels. AI text is always labelled. Without a key the dashboard still works; categories then come from keywords. (GitHub Models, used in the first version, was [retired by GitHub on 30 July 2026](https://github.blog/changelog/2026-07-30-github-models-is-now-retired/).)
- **Failures are visible:** each run lists every source with its status, so a broken feed shows up on the dashboard instead of silently missing.

### The site

- `index.html`: the latest run
- `runs/<run-id>/`: every earlier run, with previous/next links
- `archive/`: a list of all runs
- `feed.xml`: Atom feed, one entry per run
- `data/latest.json`, `data/index.json`, `data/runs/*.json`: the raw data

## Running locally

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
export GITHUB_TOKEN=$(gh auth token)          # needed for the GitHub collector
export AI_API_KEY=...                          # optional, see "Optional variables" below

.venv/bin/python -m kerinews run              # collect since the previous run, archive it, build dist/
.venv/bin/python -m kerinews collect --days 7 --dry-run --no-ai   # try it without writing the archive
.venv/bin/python -m kerinews collect --only github,confluence --dry-run
.venv/bin/python -m kerinews build            # rebuild dist/ from the archive only
python3 -m http.server --directory dist       # view at http://localhost:8000
.venv/bin/python -m unittest discover -s tests
```

## GitHub Actions

[.github/workflows/update.yml](.github/workflows/update.yml) runs the tests, collects, commits the new snapshot in `archive/`, builds `dist/` and deploys it to GitHub Pages.

- **Schedule:** every Monday at 06:23 UTC. Because each run covers the time since the previous run, you can change the `cron` line to any frequency (daily, twice a week, monthly) without losing anything.
- **Manual run:** *Actions → Update KERI News → Run workflow*. Options: start date, AI on/off, or rebuild the site only.
- **Pushes to `main`** (code, templates, config) rebuild and redeploy the site without collecting.
- **Pages:** *Settings → Pages → Source: GitHub Actions*.

### Removing a run

[.github/workflows/remove-run.yml](.github/workflows/remove-run.yml): *Actions → Remove a run → Run workflow*, and enter the run id shown on the Archive page or at the top of a run page (e.g. `2026-12-24T0838Z`). It deletes that run, commits the change and redeploys the site.

- **The most recent run** is also undone: the next update starts where the run before it ended, so the same period is collected again. You can repeat this to step back up to 12 runs.
- **An older run** is only deleted. Its period is not collected again, and its items are not shown again.
- **`all`** deletes every run and resets `archive/state.json`. The next update starts fresh and looks back 30 days.

Removed runs stay in the git history. Locally: `.venv/bin/python -m kerinews remove <run-id>`.

### Optional secrets

Add them under *Settings → Secrets and variables → Actions → Secrets*.

| Secret | Enables |
|---|---|
| `AI_API_KEY` | AI digest, meeting summaries and category labels. The key for your AI provider; it is only sent to `AI_ENDPOINT`. |
| `YOUTUBE_API_KEY` | Searching YouTube for KERI talks and interviews (YouTube Data API v3). |
| `DISCORD_BOT_TOKEN`, `DISCORD_GUILD_ID` | Activity counts for the KERI Foundation Discord. Only message counts, active-member counts and AI-generated topics are published, never names or messages. The bot needs *Read Message History*. |

Sources that need a missing secret are shown as *skipped* on the dashboard.

### Optional variables (AI provider)

Without these, AI uses OpenAI (`https://api.openai.com/v1/chat/completions`, model `gpt-4.1-mini`). Set them under *Settings → Secrets and variables → Actions → Variables* to use another OpenAI-compatible provider.

| Variable | Meaning |
|---|---|
| `AI_ENDPOINT` | Full chat-completions URL (must be `https://`). |
| `AI_MODEL` | Model name (for Azure: your deployment name). |
| `AI_AUTH_HEADER` | `authorization` (default, sends `Authorization: Bearer <key>`) or `api-key` (Azure OpenAI / Microsoft Foundry keys). |

Examples:

- **Microsoft Foundry / Azure OpenAI:** `AI_ENDPOINT` = `https://<resource>.openai.azure.com/openai/v1/chat/completions`, `AI_MODEL` = your deployment name, `AI_AUTH_HEADER` = `api-key`.
- **OpenRouter:** `AI_ENDPOINT` = `https://openrouter.ai/api/v1/chat/completions`, `AI_MODEL` = e.g. `openai/gpt-4.1-mini`.

Models that do not accept `temperature`, `max_tokens` or JSON mode (such as reasoning models) are detected on the first call and are then called without those parameters.

## Limitations

- X/Twitter and Bluesky search need paid or authenticated APIs and are not included.
- News search depends on the Google News and Bing News RSS feeds; their coverage of small outlets varies.
- LinkedIn has no public RSS feed here; LinkedIn posts appear only when Google News or Bing News indexes and returns them.
- The KERI Foundation YouTube RSS feed is sometimes unavailable (HTTP 503); this shows as a failed feed for that run, and the next run fetches the missed period.
- AI summaries can be wrong. They are labelled, and the digest links to the items it is based on.
