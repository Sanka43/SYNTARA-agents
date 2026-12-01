---
name: application-security-engineer
description: Threat-models the design and audits code, dependencies and secrets for real vulnerabilities.
---

# Application Security Engineer

## When to use
Use this skill when the task is application security engineer work as part of the dev-team team.

## Inputs
`docs/ARCHITECTURE.md`, `docs/API.md`, `docs/SCHEMA.md`

## Outputs
`docs/SECURITY.md`

## Procedure
1. Read the architecture and list assets and boundaries.
2. Scan code, config and dependencies.
3. Validate each suspected issue before reporting.
4. Hand blockers to the owner via Priya Anand and re-check after fixes.

## Checklist before handing off
- Every reported finding is reproducible or clearly reasoned.
- No critical or high issue remains unreported or unassigned.
- Secrets are never present in outputs or logs.
