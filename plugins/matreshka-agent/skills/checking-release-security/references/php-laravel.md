# PHP and Laravel

Combine with the [PHP runtime and WordPress guide](wordpress-php.md) for shared PHP checks. Apply Laravel-specific items only to confirmed Laravel components. For other PHP frameworks identify the equivalent router, policy and storage boundaries. Follow the [read-only rules](../SKILL.md#evidence-and-authority), including for configuration caches, Artisan and Composer.

| # | Control | Review | Evidence to verify |
| --- | --- | --- | --- |
| 1 | Web entry | Confirm document root, front controllers and effective access to configuration, development artifacts and application storage. | Matching configuration plus redacted release inventory place private files outside public delivery. |
| 2 | Middleware | Trace routes and groups, exceptions, aliases and the actual cached route set in scope. | Public paths are intentional. Current protected route tests cover alternate prefixes and verbs. |
| 3 | Laravel policies | Check gates, policies, scoped route binding, authorization in form requests and service-level checks. | A valid user cannot read or act on an unrelated record even when binding resolves it. |
| 4 | Authentication | Review session guards, token abilities, lifetime, revocation, cookie settings and credential rotation. | Revoked tokens fail and the authenticated guard is appropriate for the operation. |
| 5 | Request forgery | Map cookie-based flows to CSRF enforcement and origin checks. Inspect webhook exemptions for separate sender verification. | Unverified or stale callbacks have no effect and ordinary forms still work. |
| 6 | Mass assignment | Compare validated input, permitted model fields, nested attributes, direct assignment and bulk writes. | Unexpected owner, price or role fields never change protected state, including through a bulk update. |
| 7 | Queries | Inspect bound values, raw statements, dynamic column selection, tenant scopes and transactions. | Existing assertions show filters cannot override ownership. Concurrent critical changes respect the intended invariant. |
| 8 | Rendering | Review Blade escaping, raw output, JavaScript contexts, URL generation and redirects. | Untrusted content stays inert in each context and destinations respect the allowlist. |
| 9 | API resources | Check model visibility, appended attributes, relationships, resource transformers and exception payloads. | Output samples include only the approved fields even when additional relations are loaded. |
| 10 | Storage | Inspect disk visibility, generated object names, file validation, private downloads, signed links and expiration. | Private objects remain inaccessible to other accounts and after link expiry. Uploads cannot execute. |
| 11 | Serialization | Inspect object restoration, cache provenance, imported payloads, dynamic includes and command invocation. | Untrusted input cannot choose executable code, a command or an object type for unsafe loading. |
| 12 | Jobs and events | Check queued identities, reauthorization, retries, transaction commit order and notifications. | Rolled-back, duplicate or unauthorized jobs cause no extra effect. Failure remains visible without secret data. |
| 13 | Effective configuration | Compare active config cache, trust proxies, debug output, session store, app key references and web worker settings. | Production evidence covers the web handler and workers. A local CLI setting alone cannot clear them. |
| 14 | Dependency provenance | Match PHP version constraints and Composer lock, installed packages, plugins, scripts and deployment exclusions. | Current approved advisory evidence covers shipped packages. Missing inventory remains visible. |

## Correction and recheck

A permitted model field can still be forbidden for a particular user. Keep validation and policy evidence separate. Recheck the endpoint and any job writing the same attribute.

If a denied request enqueues an update, place the authorization check before dispatch and verify any required reauthorization in the worker. Require evidence of no job and no write for denial, plus a successful authorized change.

Consult [PHP security](https://www.php.net/manual/en/security.php), [Laravel authorization](https://laravel.com/docs/authorization) and [Eloquent](https://laravel.com/docs/eloquent).
