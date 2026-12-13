# Python, Django, FastAPI and Flask

Use for Python applications and background workers. Identify the running entry point, ASGI or WSGI adapter, enabled settings, router registration, worker identity and resolved environment. Inspect [existing evidence](../SKILL.md#evidence-and-authority) without importing the reviewed application. Include [API controls](api.md) where relevant.

| # | Control | Review | Evidence to verify |
| --- | --- | --- | --- |
| 1 | Runtime | Match interpreter, deployment image, active settings and dependency groups to the target. | Target-specific inventory covers the installed extras and environments. A developer virtual environment cannot clear production. |
| 2 | Django authorization | Review mixins, decorators, admin actions, queryset scoping and direct object lookups. | Wrong-tenant list, detail and update cases deny access. Admin bulk actions enforce the same policy. |
| 3 | FastAPI dependencies | Check app, router and endpoint dependencies, scopes, mounted apps and test-only overrides. | Denial evidence covers each route group in the deployed configuration, including endpoints mounted separately. |
| 4 | Flask blueprints | Trace request hooks, decorators, blueprint registration and alternate views. | A protected view reached outside the normal UI enforces its own required policy. |
| 5 | Input models | Inspect Pydantic schemas, Django forms, serializers, model binding, allowed fields and validation after conversion. | Extra owner or role fields cannot override authenticated identity or stored permissions. |
| 6 | Output filtering | Review response models, custom responses, error objects, nested serializers and returned ORM data. | Redacted evidence includes raw and streaming responses that may skip framework-level filtering. |
| 7 | Sessions and CSRF | Review server secrets by reference only, cookie flags, session rotation, CSRF exemptions and allowed origins. | Rejected credential and cross-origin writes have no side effects. Signed client session content contains no private secrets. |
| 8 | Queries | Inspect raw SQL and ORM escape hatches, user-selected sort fields, filters and tenant constraints. | Values are bound and identifiers are constrained. An unauthorized filter cannot widen access. |
| 9 | Templates | Check autoescaping, safe-marking helpers, untrusted template sources and HTML in Markdown. | Untrusted values remain inert in the target HTML, attribute, URL and script contexts. |
| 10 | Serialization | Trace job payloads, file formats, pickle use, YAML loaders and imports of stored models to trusted producers. | Disallowed formats and untrusted objects are rejected before unsafe loading. Do not deserialize supplied samples. |
| 11 | Files and processes | Review upload size, file type, storage location, path containment, subprocess arguments and temporary file lifetime. | A rejected operation cannot leave executable uploads, partial writes or unexpected process effects. |
| 12 | Background work | Check task identity, tenant context, permission changes after enqueue, retry policy, cancellation and idempotency. | A revoked or repeated task cannot repeat a charge or retain access after revocation where policy requires a fresh check. |
| 13 | Deployment | Review debug mode, host handling, proxy trust, request limits and error logging in the effective settings. | Matching error samples show no traces or secrets. Untrusted host data cannot determine sensitive links. |
| 14 | Package evidence | Compare lock or resolved inventory, private sources, native wheels and dated advisories to the released service and worker. | A report with no supported inputs or a stale Python lock leaves the affected check `NOT_RUN`. |

## Correction and recheck

If a FastAPI response model filters private fields but another handler returns a raw response, inspect that handler separately. Verify the permitted payload and confirm omission of restricted fields in current test results.

For an overly broad raw response, have the route owner restrict fields at the serializer or response boundary. Recheck the actual body, including nested fields, with authorized and unprivileged fixtures.

Consult [Django security](https://docs.djangoproject.com/en/stable/topics/security/), [FastAPI response models](https://fastapi.tiangolo.com/tutorial/response-model/) and [Flask web security](https://flask.palletsprojects.com/en/stable/web-security/).
