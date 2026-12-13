# Node.js, Express and NestJS

Use for confirmed Node.js servers, functions, workers and privileged tooling. Identify the active adapter, boot path, middleware order and loaded configuration. Static frontend tools alone do not establish Node.js hosting. For changed endpoints include [API controls](api.md). Use only matching offline [evidence](../SKILL.md#evidence-and-authority).

| # | Control | Review | Evidence to verify |
| --- | --- | --- | --- |
| 1 | Entry points | Map HTTP routers, message consumers, scheduled jobs and alternate adapters to their guards. | Route and worker inventories include aliases and newly mounted handlers, with explicit public exceptions. |
| 2 | Express middleware | Trace registration order, route prefixes, router mounts and early returns through the actual app setup. | Protected routes deny access even when reached outside the usual client navigation. |
| 3 | NestJS guards | Inspect global, controller and method guards, public metadata and the correct execution context for each transport. | The protected method remains guarded for each supported transport. A public exception applies only to its intended scope. |
| 4 | Object ownership | Verify principal, tenant and record checks in services reused by handlers and jobs. | Wrong-owner fixtures return no data and cause no enqueue, database write or external effect. |
| 5 | Request contracts | Check parser and multipart limits, allowed body fields, DTO validation, coercion and Nest validation pipe configuration. | Over-limit inputs stop early. Unexpected privilege fields cannot affect stored state. |
| 6 | Responses | Review serializers, manually written responses, exception filters, streams and ORM objects. | Redacted success and error samples expose only permitted fields including on alternate response paths. |
| 7 | Session lifecycle | Inspect session storage, rotation, expiry, logout, cookie flags, token validation and CSRF policy. | Revoked credentials fail. Authentication creates fresh session state. Cookie-based writes require valid origin protection. |
| 8 | Proxy trust | Match Express `trust proxy`, forwarded metadata, TLS termination, host handling and source limits to the deployed topology. | Only trusted intermediary metadata affects identity, scheme, redirects and limits. |
| 9 | Resource limits | Review timeouts, bounded parsing, event-loop blocking work, streaming backpressure, concurrency and cancellation. | Approved tests or metrics show oversized or cancelled work releases resources within policy. |
| 10 | Data access | Trace query parameters, dynamic identifiers, NoSQL filter construction and object merges. | Input cannot change fixed ownership predicates, select arbitrary fields or override protected defaults. |
| 11 | Files and child processes | Inspect upload placement, canonical path checks, command selection, arguments and process identity. | Denied actions leave no files or processes. Only approved paths and fixed operations are reachable. |
| 12 | External calls | Apply destination, redirect, time and response bounds to URL fetches, webhooks and provider clients. | A failed or rejected provider response cannot authorize an operation or trigger an uncontrolled retry. |
| 13 | Async failures | Review rejected promise handling for the installed framework version, error middleware, job retries and log redaction. | A failed task has a visible safe outcome and one authorized effect at most. Logs omit sensitive payloads. |
| 14 | Runtime and packages | Identify the deployed Node release, lock resolution, workspaces, lifecycle scripts and native add-ons. | Matching dependency and runtime evidence covers the shipped service. Do not run installation hooks. |

## Correction and recheck

A successful NestJS login test leaves object ownership unverified. If the service is shared with a queue, review both callers and reuse the same service proof only where the principal and enforcement are identical.

If a denied job still starts, have the service owner bind the original caller and resource to the task and enforce the intended policy before work starts. Verify one permitted job and zero prohibited effects across the API and consumer.

Consult [Node.js security practices](https://nodejs.org/en/learn/getting-started/security-best-practices), [Express production security](https://expressjs.com/en/advanced/best-practice-security.html) and [NestJS authorization](https://docs.nestjs.com/security/authorization).
