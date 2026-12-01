# SYNTARA Agents

Public catalog of agent packages for RuXt. Every folder in `agents/` is one agent. On each push to `main`, GitHub Actions validates the agents, packs them into `.ruxt` files, builds `catalog.json` (with a SHA-256 for every package) and publishes everything to GitHub Pages.

Site: https://sanka43.github.io/SYNTARA-agents/

## Agents

The software-development team (see [TEAM.md](TEAM.md) for who reads and writes which file):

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

## Install an agent

1. Download its `.ruxt` file from the site.
2. In RuXt, import the package and review the permissions it shows.

Check a download with the SHA-256 shown on the site (or in `catalog.json`).

## Add or change an agent

1. Create `agents/<slug>/` with `manifest.json` (`ruxt-agent-package/v3`), `agent.md` and a skill file.
2. Run `npm test` and `npm run build` (needs Node 20+). The output goes to `dist/`.
3. Open a pull request. CI runs the same checks; merging to `main` publishes.

### Rules for this public catalog

- No `mcpServers`, no app integrations, no desktop control, and no scripts or binaries (`.py`, `.js`, `.ps1`, `.exe`, ...). Agents that run code are reviewed manually and are not published here.
- No private or generated files (`memory.json`, logs, `.env`, `CLAUDE.md`).
- `slug` must equal the folder name; `version` must look like `1.0.0`; bump it when the agent changes.
- Files are at most 1 MB each and 5 MB per package.

## One-time setup

In the repository settings, open **Pages** and set **Source** to **GitHub Actions**.
