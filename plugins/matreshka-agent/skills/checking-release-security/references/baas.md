# Supabase and Firebase

Use for browser or mobile clients accessing managed data, storage or functions. Inventory the provider, project alias, environment, service, client type and effective identity. Apply [database controls](databases.md) where relevant. Require policy and denial evidence for each service in scope. Never obtain or exercise a key, launch an emulator or contact a provider during this [review](../SKILL.md#evidence-and-authority).

| # | Control | Review | Evidence to verify |
| --- | --- | --- | --- |
| 1 | Client configuration | Distinguish publishable, anonymous or project identification values from privileged server keys and admin credentials. | Release bundles contain only values intended for public clients. A public key by itself does not prove an access defect. |
| 2 | Identity | Verify the issuer, audience and lifetime of identities, membership authority, revocation and the source of role claims. | Self-editable profile fields cannot grant privileges. Expired or revoked access follows the approved policy. |
| 3 | Supabase grants | Match exposed schemas and objects, grants and RLS state to anonymous, authenticated and service roles. | A newly exposed table is covered by the intended policy. Existing tables cannot stand in for new ones. |
| 4 | Supabase row policies | Compare effective select, insert, update and delete policies including old and new ownership. | Guest, owner and unrelated authenticated fixtures show both legitimate writes and denial of tenant reassignment. |
| 5 | Views and RPC | Review view execution identity, privileged database functions, allowed callers and explicit ownership checks. | An indirect function or view cannot reveal or modify extra rows available only to its owner. |
| 6 | Supabase Storage | Check bucket visibility, object policies, folder ownership, signed links, overwrite and deletion separately. | Listed, read, replaced and deleted objects stay within the permitted tenant. Public assets remain intentionally available. |
| 7 | Supabase Realtime | Inspect channel authorization, event sources and row or channel filters for the enabled feature. | Unrelated subscriptions receive no private events. Reconnect and membership changes respect the configured policy. |
| 8 | Firestore rules | Match rules to document and collection paths including nested collections, overlapping grants and queries. | Current rules tests cover get, list and writes. Query constraints match the authorized result set. |
| 9 | Firebase Realtime Database | Inspect inherited read and write grants, child validation, multi-path changes and deletion permissions. | A broad ancestor permission cannot defeat the intended boundary. Unauthorized partial updates leave all targets unchanged. |
| 10 | Firebase Storage | Check distinct storage rules for path identity, ownership, metadata, content limits and replacement. | Evidence covers reads and writes independently of Firestore document rules. |
| 11 | Server privileges | Trace Supabase elevated clients and Firestore server SDK calls to server authorization and cloud IAM. | Current server tests reject cross-user actions even when client policies are bypassed by design. |
| 12 | Functions | Review authenticated and public functions, token verification, abuse limits, side effects and sensitive responses. | Denied calls trigger no privileged work or billable action. Attestation cannot replace user authorization. |
| 13 | Policy rollout | Match migrations or rules to the exact environment and deployed revision. Check separate development and production targets. | A matching emulator report supports that ruleset. Deployment claims also require evidence of the deployed rules. |
| 14 | Coverage | Compare guests, owners, peers, other tenants and privileged identities across each applicable resource and operation. | Current approved reports list executed assertions, allowed cases and explicit denials. Missing products or roles remain separate gaps. |

## Correction and recheck

A passing client rules suite does not verify a privileged server path. Split the results. If storage policy evidence is absent, keep that gap visible even when document access passed.

For an exposed object, have the owner restrict the responsible grant, service rule or privileged function. Verify a legitimate request and an unrelated identity on the same product and deployment. Do not replace public client keys as a substitute for authorization.

Consult [Supabase RLS](https://supabase.com/docs/guides/database/postgres/row-level-security), [Supabase Storage](https://supabase.com/docs/guides/storage/security/access-control), [Firestore security rules](https://firebase.google.com/docs/firestore/security/get-started), [Firebase identity](https://firebase.google.com/docs/rules/rules-and-auth) and [rules testing](https://firebase.google.com/docs/rules/unit-tests).
