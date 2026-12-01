# SYNTARA Agents

Public catalog of agent packages for RuXt. Every folder in `agents/` is one agent. On each push to `main`, GitHub Actions validates the agents, packs them into `.ruxt` files, builds `catalog.json` (with a SHA-256 for every package) and publishes everything to GitHub Pages.

Site: https://sanka43.github.io/SYNTARA-agents/

## Agents

### Dev Team

Software-development agents (see [teams/dev-team.md](teams/dev-team.md) for who reads and writes which file):

| Agent | Role |
|---|---|
| Priya Anand | Team Lead & Product Manager |
| Marcus Hale | Software Architect |
| Julian Vance | Senior Frontend Developer |
| Sofia Marin | Backend Architect & Engineer |
| Daniel Okafor | Database Engineer |
| Kenji Mori | DevOps & CI/CD Engineer |
| Hannah Weiss | Code Reviewer |
| Tomás Rivera | QA & Test Automation Engineer |
| Ingrid Falk | Application Security Engineer |
| Leo Chen | Technical Writer |

### Marketing Team

Social-media marketing agents for a global audience (see [teams/marketing-team.md](teams/marketing-team.md)). They draft and plan; they never publish, log in to accounts or ask for credentials.

| Agent | Role |
|---|---|
| Amara Okoye | Marketing Lead & Campaign Manager |
| Lucas Moreau | Social Media Strategist |
| Yuki Tanaka | Audience & Trend Researcher |
| Chloe Bennett | Content Creator & Copywriter |
| Mateo Silva | Short-Video Strategist |
| Zara Haddad | Instagram & Visual Curator |
| Oliver Grant | LinkedIn & X Thought-Leadership Writer |
| Nadia Petrov | Community Manager |
| Rahul Mehta | Paid Social Strategist |
| Elena Costa | Analytics & Growth Reporter |
| Samuel Adeyemi | Brand & Compliance Reviewer |

### Individual agents

Not part of the Dev Team; each one works on its own and is downloaded on its own.

| Agent | Role | Notes |
|---|---|---|
| Omer Balika | Blender 3D expert | Runs a local Python tool server and a Blender add-on to drive the Blender installed on your PC (Blender 3.6+ required). Download from the site and import it in RuXt; RuXt asks for approval. |

## Install an agent or a whole team

**One agent**: download its `.ruxt` file from the site, then in RuXt use *Import package* and review the permissions it shows.

**A whole team**: download the team's `.ruxtteam` file (the *Download whole team* button), then in RuXt use *Import team*. RuXt checks every member against the checksums in the file, shows the combined permissions, and installs all members or none. Agents you already have are skipped.

A `.ruxtteam` file is a tar archive with `team.json` and `packages/<slug>.ruxt` for each member. `catalog.json` lists each team (`teams[]`: members, lead, bundle URL, sha256) so RuXt can also install a team straight from the catalog.

Check a download with the SHA-256 shown on the site (or in `catalog.json`).

## Teams

A team is a file `teams/<id>.json` (`id`, `name`, `description`, `lead`, optional `order`) plus the agents whose `manifest.json` has `"team": { "id": "<id>" }`. The build creates `dist/teams/<id>.ruxtteam`. An agent that runs code cannot be in a team.

## Add or change an agent

1. Create `agents/<slug>/` with `manifest.json` (`ruxt-agent-package/v3`), `agent.md` and a skill file.
2. Run `npm test` and `npm run build` (needs Node 20+). The output goes to `dist/`.
3. Open a pull request. CI runs the same checks; merging to `main` publishes.

### Rules for this public catalog

- No `mcpServers`, no app integrations, no desktop control, and no scripts or binaries (`.py`, `.js`, `.ps1`, `.exe`, ...).
- The only exception is the allowlist `TRUSTED_CODE_AGENTS` in `scripts/validate.mjs`. An agent on it may ship Python files and one `python ${agentDir}/...` MCP server, nothing else. Adding or updating one is a manual-review decision: read every `.py` file first. Such agents are marked `runsCode` in `catalog.json`, are never shown in RuXt's in-app remote list, and are only installed by downloading from the site and importing.
- `team` in `manifest.json` (`dev-team` or `marketing-team`) puts an agent in a team section on the site. Agents without it appear under Individual agents.
- No private or generated files (`memory.json`, logs, `.env`, `CLAUDE.md`).
- `slug` must equal the folder name; `version` must look like `1.0.0`; bump it when the agent changes.
- Files are at most 1 MB each and 5 MB per package.

## One-time setup

In the repository settings, open **Pages** and set **Source** to **GitHub Actions**.
