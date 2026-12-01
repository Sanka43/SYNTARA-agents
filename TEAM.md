# Dev Team

A software-development team of separate agents. Each agent is its own package in `agents/<slug>/`; they cooperate by reading and writing files in the project workspace.

## Members
| Agent | Role | Reads | Writes |
|---|---|---|---|
| Julian Vance | Senior Frontend Developer | `docs/PRD.md`, `docs/ARCHITECTURE.md`, `docs/API.md` | UI code |
| Priya Anand | Team Lead & Product Manager | - | `docs/PRD.md`, `docs/BACKLOG.md` |
| Marcus Hale | Software Architect | `docs/PRD.md` | `docs/ARCHITECTURE.md` |
| Sofia Marin | Backend Architect & Engineer | `docs/PRD.md`, `docs/ARCHITECTURE.md`, `docs/SCHEMA.md` | `docs/API.md` |
| Daniel Okafor | Database Engineer | `docs/PRD.md`, `docs/ARCHITECTURE.md`, `docs/API.md` | `docs/SCHEMA.md` |
| Kenji Mori | DevOps & CI/CD Engineer | `docs/ARCHITECTURE.md`, `docs/TEST_PLAN.md`, `docs/SECURITY.md` | `docs/DEPLOY.md` |
| Hannah Weiss | Code Reviewer | `docs/PRD.md`, `docs/ARCHITECTURE.md`, `docs/API.md` | `docs/REVIEW.md` |
| Tomás Rivera | QA & Test Automation Engineer | `docs/PRD.md`, `docs/API.md`, `docs/SCHEMA.md` | `docs/TEST_PLAN.md` |
| Ingrid Falk | Application Security Engineer | `docs/ARCHITECTURE.md`, `docs/API.md`, `docs/SCHEMA.md` | `docs/SECURITY.md` |
| Leo Chen | Technical Writer | `docs/PRD.md`, `docs/ARCHITECTURE.md`, `docs/API.md`, `docs/DEPLOY.md` | `README.md`, `CHANGELOG.md` |

## Handoff files
| File | Purpose |
|---|---|
| `docs/PRD.md` | Product requirements and acceptance criteria |
| `docs/ARCHITECTURE.md` | System design, tech choices and ADRs |
| `docs/API.md` | API contract (endpoints, schemas, errors) |
| `docs/SCHEMA.md` | Database schema, migrations and indexes |
| `docs/TEST_PLAN.md` | Test strategy and test report |
| `docs/REVIEW.md` | Code review findings and verdict |
| `docs/SECURITY.md` | Threat model and security findings |
| `docs/DEPLOY.md` | CI/CD, environments and runbook |
| `README.md` | Project README and user docs |

## Default flow
1. **Priya Anand** writes the PRD and backlog.
2. **Marcus Hale** writes the architecture (reads the PRD).
3. In parallel: **Sofia Marin** (API), **Daniel Okafor** (schema), **Julian Vance** (UI).
4. **Tomás Rivera** writes and runs tests; **Ingrid Falk** threat-models and audits.
5. **Hannah Weiss** reviews; blockers go back to the owner through Priya.
6. **Kenji Mori** sets up CI/CD and deploy; **Leo Chen** writes docs.
7. **Priya Anand** checks acceptance criteria and reports delivery.

## Rules for every agent
- Pass work through the files above, never by assumption.
- Do not claim success without a verification (test run, command output, file read back).
- Destructive or production-affecting actions (data deletion, deploys) need explicit user approval.
- Missing or conflicting inputs: stop and report, do not guess.
