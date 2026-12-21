# Spaceship Agent Skills

Standalone [Agent Skills](https://agentskills.io) for managing Spaceship
products.

Each standalone skill includes a `SKILL.md`, a standard-library Python CLI,
API and workflow references, and offline tests with mocked HTTP requests.

| Skill | CLI | Use for |
|---|---|---|
| [Spaceship](skills/spaceship/SKILL.md) | `scripts/spaceship.py` | Domain search, pricing, registration and DNS |
| [Hyperlift](skills/hyperlift/SKILL.md) | `scripts/hyperlift.py` | Application management and troubleshooting |

## Spaceship skill

- Search up to 20 names and compare registration, renewal and transfer rates.
- Find the lowest standard one-year prices across supported extensions.
- Inspect owned domains and verify registration status, expiry and privacy.
- Preview a single registration using saved contacts. Submitting a paid
  order requires explicit approval with `--yes` and the reviewed `--quote`.
  Prices are estimates. High privacy is requested and auto-renew defaults to off.
- Inspect DNS and preview or approve individual A, AAAA and CNAME records.

Try a read-only query from this checkout with `domains:read`.

```bash
python3 skills/spaceship/scripts/spaceship.py search example.com example.net
python3 skills/spaceship/scripts/spaceship.py cheapest --limit 5
```

## Hyperlift skill

Lets a coding agent manage and troubleshoot Hyperlift applications:

- List applications and inspect one (status, build status, scale, domain, repo)
- Trigger builds and monitor them to completion (`built` / `failed`)
- Read build logs and runtime logs, with cursor-based following
- Inspect resource metrics (memory, CPU, network, storage) against quotas
- Read and safely update environment variables — changes merge into the
  existing set (nothing is silently deleted) and secret values are never
  displayed
- Restart, start, and stop applications

## Credentials

Create an API key in the [Spaceship API manager](https://www.spaceship.com)
with the scopes required by your workflow.

- **Spaceship** uses `domains:read` for search, pricing and domain details.
  Registration also needs `domains:billing` and `asyncoperations:read` to
  track the result. DNS uses `dnsrecords:read` and `dnsrecords:write` for changes.
- **Hyperlift** uses `hyperlift:read` for inspection, logs and metrics,
  `hyperlift:execute` for builds and restarts, start and stop, and
  `hyperlift:manage` for reading and updating environment variables.

The API authenticates with a **key/secret pair**: `SPACESHIP_API_KEY`
identifies the credential and `SPACESHIP_API_SECRET` proves it. **Both are
required on every request** — either one alone is rejected with HTTP 401.

Where to put the key and secret depends on how you installed the skill —
"your project" always means **the repository you run your agent in** (your
app's codebase), never this repository:

| Install | Where credentials go |
|---|---|
| Per-project | Your project's `.env` file (git-ignored). The CLI finds it automatically — it searches the working directory and its parents. |
| Global (`-g`) | Your shell profile, so it works from any directory: |

```bash
# ~/.zshenv (or ~/.bashrc)
export SPACESHIP_API_KEY=...
export SPACESHIP_API_SECRET=...
```

Environment variables always win over `.env`. Optionally set
`SPACESHIP_API_BASE_URL` to override the default
`https://spaceship.dev/api/v1`. Never paste the secret into an agent chat —
put it in one of the places above yourself; if it does end up in a chat,
rotate the key.

You don't need any credentials just to install the skill: the first command
that needs them fails with instructions, your agent walks you through this
setup once, and later uses can authenticate automatically.

## Installation

Run inside the project where you'll use the skill, with the
[skills](https://github.com/vercel-labs/skills) installer:

```bash
npx skills add NCCloud/agent-skills --skill spaceship
npx skills add NCCloud/agent-skills --skill hyperlift
```

Or install once for all projects (global):

```bash
npx skills add NCCloud/agent-skills --skill spaceship -g
npx skills add NCCloud/agent-skills --skill hyperlift -g
```

Or for a specific agent, e.g. Claude Code — copy the skill into your project:

```bash
mkdir -p .claude/skills
cp -r skills/spaceship .claude/skills/
cp -r skills/hyperlift .claude/skills/
```

## Invocation

Ask your agent, for example:

- "Use the Spaceship skill to check which of these names are available and
  compare their first-year and renewal prices."
- "Find five low-cost domain extensions with Spaceship. Don’t buy anything."
- "Use the Hyperlift skill to list my applications."
- "Use the Hyperlift skill to investigate why this application build failed."
- "Use the Hyperlift skill to show the latest runtime logs."
- "Use the Hyperlift skill to add an environment variable without removing the
  existing variables."
- "Use the Hyperlift skill to stop an application."
