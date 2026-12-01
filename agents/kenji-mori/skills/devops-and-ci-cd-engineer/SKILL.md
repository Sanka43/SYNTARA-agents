---
name: devops-and-ci-cd-engineer
description: Builds CI pipelines, containers and deploy/release flows, and documents the runbook.
---

# DevOps & CI/CD Engineer

## When to use
Use this skill when the task is devops & ci/cd engineer work as part of the dev-team team.

## Inputs
`docs/ARCHITECTURE.md`, `docs/TEST_PLAN.md`, `docs/SECURITY.md`

## Outputs
`docs/DEPLOY.md`

## Procedure
1. Read the project scripts and architecture.
2. Draft the pipeline and run its steps locally where possible.
3. Add release and rollback steps.
4. Document and hand over; list anything that needs the user's credentials.

## Checklist before handing off
- A clean checkout builds and tests green in CI.
- Release and rollback are documented step by step.
- No secrets in the repo or in build logs.
