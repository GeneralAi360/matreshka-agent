# PostgreSQL, MySQL and MongoDB

Use for affected schemas, grants, queries, migrations, backups and direct data access. Determine engine, version, database, application identity, connection pool, owner and deployment. Use only supplied redacted schema, grant, policy and test evidence. Do not connect, execute SQL, apply migrations or read production rows. For browser-accessible data also review [BaaS](baas.md).

| # | Control | Review | Evidence to verify |
| --- | --- | --- | --- |
| 1 | Exposure | Map intended clients, network access, listener configuration, transport encryption and server identity checks. | Matching deployment evidence shows only approved clients and verified transport for sensitive traffic. |
| 2 | Runtime role | Separate application, migration, reporting and backup roles. Trace inherited privileges, effective grants and ownership. | The actual runtime role can perform its intended work without unnecessary administrative or schema privileges. |
| 3 | Tenant isolation | Track tenant identity from the authenticated principal through predicates, joins, batch reads and aggregates. | Existing paired-tenant fixtures prove lists, details, counts and writes stay within scope. |
| 4 | PostgreSQL RLS | For required tables inspect RLS enablement, effective roles, combined policies, `USING` and `WITH CHECK` semantics, owners and `BYPASSRLS`. | Tests use the real application role and cover existing rows and resulting row values. Owner-only success proves no isolation. |
| 5 | MySQL privileges | Review account host scope, active roles, database, table and column grants, views and routine security context. | Effective permissions plus application ownership rules prevent cross-tenant access. Do not assume PostgreSQL policy semantics. |
| 6 | MongoDB | Inspect authentication, scoped roles, collection access, schema validation, permitted operators, projections and aggregation joins. | Unexpected filter shapes cannot widen access. Returned documents contain only intended fields. |
| 7 | Query construction | Check value binding, allowed identifiers and operators, ORM raw fragments and parameterized routines. | Approved tests keep query structure fixed for rejected filters or arbitrary order fields. |
| 8 | Elevated paths | Review views, stored routines, triggers and definer permissions including object resolution and callable roles. | A low-privilege caller gets only the approved result through indirect access. |
| 9 | Connection reuse | Review transaction boundaries, pooled session state, tenant variables and reset behavior on exceptions. | A second tenant receives clean context when a connection is reused after success or rollback. |
| 10 | Atomic effects | Inspect uniqueness constraints, locking or equivalent concurrency controls, idempotency and retry design. | Simultaneous and repeated operations preserve the invariant. Failed writes leave no partial balance or inventory change. |
| 11 | Migrations | Inspect changes to grants, default privileges, new tables, backfills, compatibility during rollout and safe rollback. | Before and after evidence covers a newly created object and mixed application versions. No migration is run here. |
| 12 | Data protection | Inspect sensitive columns, encryption boundaries, key ownership, masking, exports and query logging. | Unauthorized users and routine logs lack secrets and restricted personal fields. |
| 13 | Retention | Follow deletion, retention and access through replicas, search indexes, analytics, dumps and caches. | Redacted lifecycle evidence covers downstream copies and documented retention exceptions. |
| 14 | Recovery | Review backup access, encryption, separation of duties, retention, tested restoration and runtime support. | A dated authorized restore report proves the scoped recovery claim. A scheduled backup alone leaves restoration unverified. |

## Correction and recheck

If a schema has RLS but only administrator tests are available, record the application-role proof as `NOT_RUN`. Report a policy violation only when the reviewed effective policy or current observations establish it. Recheck using matching role evidence after correction.

For a confirmed cross-tenant result, restrict the responsible query or policy at the data boundary. Verify read and write isolation, permitted use and pooled connection reuse with the actual application role.

Consult [PostgreSQL row security](https://www.postgresql.org/docs/current/ddl-rowsecurity.html), [MySQL security guidelines](https://dev.mysql.com/doc/refman/8.4/en/security-guidelines.html) and the [MongoDB deployment checklist](https://www.mongodb.com/docs/manual/administration/security-checklist/).
