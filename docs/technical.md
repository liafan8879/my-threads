# Autoposter technical reference

Autoposter supports Python 3.10 or newer and depends on `certifi` for a consistent TLS trust store. All commands run
inside a storage folder containing `autoposter.yaml`, or with `AUTOPOSTER_ROOT` set to that folder.

## Commands

```text
autoposter post [list]
autoposter post check
autoposter post run [--dry-run]
autoposter post mark <note> <network> <url|no>

autoposter threads [summary] [--account <name>]
autoposter threads authorize|check|fetch|viral|engaged|exchange|refresh [--account <name>]

autoposter feedback threads
```

`threads authorize` signs in through Meta's authorization window (`threads_app_id`, `threads_redirect_uri`,
the app secret) and saves a long-lived token; it is interactive and refuses `--json`. A missing app ID or secret is
asked in the terminal (the secret without echo) and saved to the keys folder; if Meta refuses the code exchange,
values typed in that run are removed. `post list` displays the queue. `check` also validates strict scheduling and reachable Threads media, and exits 1
when it finds a problem. `run --dry-run` performs no network writes. `fetch` reads network statistics, `summary`
compares them with the previous fetch, and `viral` exports posts above the configured median tiers. `feedback`
creates `.autoposter/state/model/<network>.md` for the model's next draft batch.

Every command accepts `--json`. The CLI prints one object:

```json
{"ok": true, "command": "post", "output": "...", "error": "", "exit_code": 0}
```

Human-readable output and errors remain strings inside the envelope. An unexpected exception keeps any output
already produced, puts its traceback in `error`, and exits 1. Usage errors exit 2. A module's non-zero exit code is
preserved with and without `--json`.

## `autoposter.yaml`

The file is a flat YAML subset: `key: value` and one-line lists `[a, b]`.

| key | purpose | default |
| --- | --- | --- |
| `content_language` | language or one-line language list for profile, rules, hypotheses, and model-written drafts | inferred from profile and previous posts |
| `posts` | folder containing post notes | `posts` |
| `hypotheses` | folder containing hypothesis notes | `hypotheses` |
| `threads_app_id` | Threads app ID for `threads authorize` (not a secret); else `.autoposter/keys/threads-app-id`, which `threads authorize` asks for and writes | empty |
| `threads_redirect_uri` | redirect address registered in the app for `threads authorize` | `https://localhost/` |
| `threads_viral` | Threads viral-note folder | `statistics/threads/viral` in the template |
| `threads_viral_<account>` | viral-note folder for a named Threads account | `threads/viral-<account>` |
| `state` | state, journals, fetched statistics, and briefs | `.autoposter/state` |
| `keys_dir` | local secret files | `.autoposter/keys` |
| `post_send` | storage-wide permission to send (`yes`/`no`) | `no` |
| `approval_mode` | `explicit` requires `approved: yes`; `publish_field` is the Life OS compatibility mode | `explicit` |
| `post_late_hours` | refuse a post later than this | `12` |
| `minimum_post_interval_minutes` | safety interval checked by `post check` | `30` |
| `allow_unapproved` | dangerous: allow scheduled drafts without owner approval | `no` |
| `allow_high_frequency` | dangerous: disable the minimum interval check | `no` |
| `allow_link_every_post` | dangerous: allow a repeated link in every post | `no` |
| `actions_auto_refresh_tokens` | let Actions refresh Meta tokens when at most ten days remain | `no` |
| `post_media_dir` | local root of media exposed at `post_media_url` | unset |
| `post_media_url` | public base URL corresponding to `post_media_dir` | empty |
| `post_media_deny` | media base names that must never be published | `[]` |

Under `AUTOPOSTER_LIFEOS=1`, missing compatibility settings preserve the old Life OS behavior:
`approval_mode: publish_field`, no new interval guard, and no repeated-link guard. Explicit config values win.

## Post files

Each Markdown file in `posts/` has frontmatter followed by the post text:

```markdown
---
publish: 2030-01-15 10:00
approved: yes
networks: [threads]
language: en
account: secondary
image: https://example.com/image.jpg
---

First part.

---

Second part.

--- comment after 2 min

A follow-up comment under the first part.
```

`publish` uses local time. Without it, the file is a draft. `language` records the one content language used by this
post and enables per-language feedback statistics. `account` selects a named Threads token and may only be used
with Threads. In Threads, `---` creates a reply chain. `--- comment` replies to the first post; `after N min`
or `after N sec` delays that part, up to 15 minutes. Other networks join the parts into one post.

Threads media may be embedded as `![[path/image.jpg]]` or `![](https://...)`. One item creates an image or video
post; several items create a carousel in order, up to 20 mixed items. Images are JPEG/PNG up to 8 MB. Videos are
MP4/MOV up to 1 GB and five minutes. Local media must be inside `post_media_dir`; its public URL is formed from
`post_media_url`. `post_media_deny` blocks named files.

Threads takes no file from the computer: Meta's servers download every item from its address, so the address must
be public and reachable from them; plain `http://` works. `post check` requests the address from this computer and
cannot tell whether Meta reaches it. When Meta cannot download a file, the container ends as `ERROR` with
`FAILED_DOWNLOADING_VIDEO` or, more often, with `UNKNOWN`; the post is not published and stays in the queue. A host
in a country where Meta is blocked and a private repository (the GitHub Actions storage included) both fail this way.

After a successful publish, Autoposter writes `published_<network>: <url>` into frontmatter and records the same
result in `<state>/posts.json`. Once every network succeeds, the note moves to `posts/published/`.

If a request may have reached a network but no response arrived, the journal records an unknown outcome and the
queue never retries it blindly. Check the network, then run:

```text
autoposter post mark <note> <network> <published-url>
autoposter post mark <note> <network> no
```

The first records success; `no` confirms that nothing was published and permits the next run to retry.

## Secrets and environment

Secret files contain one unquoted line and should be mode 600:

| network | file | environment fallback |
| --- | --- | --- |
| Threads | `.autoposter/keys/threads-token` | `THREADS_TOKEN` in the storage `.env` |
| named Threads account | `.autoposter/keys/threads-token-<account>` | — |
| Threads authorize/exchange/refresh | `.autoposter/keys/threads-app-secret` | `THREADS_APP_SECRET` |

The Threads token and app secret are taken from the process environment first, then from
`.autoposter/keys/keys.env` and the storage `.env`, and from the file last. Public account identifiers stay in
`autoposter.yaml`.

Meta revokes every token of an account when its password changes; the API then answers `The session has been
invalidated…`. A revoked token cannot be refreshed: run `threads authorize` again.

## State and feedback loop

The state folder contains `threads.json`, named-account `threads-<account>.json`, previous fetches,
`posts.json`, and generated model briefs. Fetching keeps old statistics when an individual
insight request fails and stops additional requests when Meta reports a rate limit.

The intended loop is:

1. `fetch` current statistics;
2. inspect `summary` and run `viral`;
3. run `autoposter feedback threads`;
4. let the model read the brief, profile, rules, hypotheses, and full statistics;
5. create a small batch in `content_language`, always with `approved: no`.

If `content_language` is absent, the brief tells the model to infer it from the profile and previous posts.

There is no built-in dashboard. The owner's model presents statistics in whatever form the owner prefers; by
default it writes `statistics/<network>/report-YYYY-MM-DD.md` (see `AI-SETUP.md`, step 8).

## Scheduling

### macOS

```text
schedulers/macos/install.sh /absolute/path/to/storage
```

The installer creates the launchd job `tools.autoposter.queue`, which runs the queue at once and then every 5
minutes, and appends the output to `.autoposter/scheduler.log`. Set `AUTOPOSTER_BIN` when `autoposter` is not on
`PATH`. Running the installer again replaces the job. Remove it with
`launchctl bootout gui/$(id -u)/tools.autoposter.queue` and
`rm ~/Library/LaunchAgents/tools.autoposter.queue.plist`. Install only one scheduler for a storage folder.

### Windows

```powershell
schedulers/windows/install.ps1 -Storage C:\path\to\storage
```

Add `-Autoposter <venv>\Scripts\autoposter.exe` when `autoposter` is not on `PATH`. The task runs the venv's
`pythonw.exe -m autoposter.scheduled post run` every 5 minutes, so no window opens, and appends the output to
`.autoposter\scheduler.log`. Remove it with `Unregister-ScheduledTask -TaskName Autoposter`. Install only one
scheduler for a storage folder.

### GitHub Actions

Copy `template/` into the root of a private repository and keep `.github/workflows/autoposter.yml`. Define the
secrets `THREADS_TOKEN` and `THREADS_APP_SECRET`. The workflow runs every 15 minutes, publishes approved due posts, and commits changed notes plus the journal.

With `actions_auto_refresh_tokens: no`, it warns when a token has at most ten days left. With `yes`, it refreshes
only at that threshold and writes the new value back with `gh secret set`. Automatic refresh requires
`AUTOPOSTER_SECRETS_TOKEN`, a GitHub token allowed to update Actions Secrets; `GITHUB_TOKEN` is not sufficient.

## Life OS integration

[Life OS](https://lifeos.antonlozhkin.ru/en/) invokes the external command with `--json` and these variables:

- `AUTOPOSTER_ROOT`: current vault;
- `AUTOPOSTER_CONF`: its external secret directory;
- `AUTOPOSTER_CONFIG=lifeos.yaml`;
- `AUTOPOSTER_LIFEOS=1`: compatibility defaults described above.

The command can be selected explicitly with `AUTOPOSTER_BIN`. Autoposter contains no imports from Life OS.

## Networks in this release

This release offers Threads only. VK, the Telegram channel and Instagram stay in the code, switched off in
`autoposter/networks.py`: their commands, post `networks:` values and feedback are refused as not in this release.
To bring one back, add it to `RELEASE` there. Life OS (`AUTOPOSTER_LIFEOS=1`) and development
(`AUTOPOSTER_ALL_NETWORKS=1`, set by the tests) keep all four.

## Development

Run `bash check`. It compiles Python, checks scheduler syntax, runs network checks without internet, exercises the
queue and JSON contract, performs a dry run in a clean template, and scans the product against private stop words
from the configured vaults. The repository must not contain `.autoposter/`, `__pycache__/`, real keys, or private
names and paths.
