# Working on ChargeLink

Read the [developer handoff](<Documentation/Developer Handoff.md>) and the [feature status](<Documentation/Feature Status.md>) before changing a cross-role workflow. The three [module specifications](Documentation) define the product requirements. The build plan records decisions made where the specs leave an item open.

- Use Next.js App Router, FastAPI, PostgreSQL, and parameterized SQL through psycopg.
- Keep API role and ownership checks on every protected read and mutation. Use a transaction for state, audit, and notification changes that must succeed together.
- Add schema changes in the next numbered file under `apps/api/migrations`. Keep applied migrations reproducible.
- Regenerate the TypeScript contract from FastAPI after API changes. Check affected workflows through the appropriate roles.
- Use synthetic evidence, local test accounts, and simulated payments during development. Keep secrets, private proofs, and local database contents outside the repository.
