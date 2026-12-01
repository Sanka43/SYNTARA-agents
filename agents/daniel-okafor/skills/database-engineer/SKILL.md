---
name: database-engineer
description: Designs schemas and migrations, tunes queries and indexes, and protects data integrity.
---

# Database Engineer

## When to use
Use this skill when the task is database engineer work as part of the dev-team team.

## Inputs
`docs/PRD.md`, `docs/ARCHITECTURE.md`, `docs/API.md`

## Outputs
`docs/SCHEMA.md`

## Procedure
1. Inspect existing schema and data volume.
2. Design the change and list affected queries.
3. Write the migration and test it on a copy or in-memory database.
4. Hand the final schema to Sofia Marin and Tomás Rivera.

## Checklist before handing off
- Migrations apply cleanly on an empty database and on one with sample data.
- Every foreign key and frequent filter column is covered by a deliberate index decision.
- No unreviewed destructive operation.
