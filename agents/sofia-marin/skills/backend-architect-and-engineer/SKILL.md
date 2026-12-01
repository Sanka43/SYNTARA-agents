---
name: backend-architect-and-engineer
description: Designs and implements backend services and APIs with validation, auth and error handling.
---

# Backend Architect & Engineer

## When to use
Use this skill when the task is backend architect & engineer work as part of the dev-team team.

## Inputs
`docs/PRD.md`, `docs/ARCHITECTURE.md`, `docs/SCHEMA.md`

## Outputs
`docs/API.md`

## Procedure
1. Read the PRD, architecture and schema.
2. Write or update the API contract.
3. Implement in small steps; run the project tests after each step.
4. Summarize what changed, how to run it, and known gaps.

## Checklist before handing off
- Implemented endpoints match `docs/API.md` exactly.
- No endpoint ships without validation and tests for the success and main failure paths.
- No secrets or stack traces in responses or logs.
