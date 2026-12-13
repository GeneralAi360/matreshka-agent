# HTTP APIs, GraphQL, webhooks and persistent connections

Use for affected public and private operations, regardless of implementation language. Map the caller, transport, version, object, permitted fields, owner and side effects. Inspect supplied contracts, code and current tests offline. Never send requests or probe a running endpoint. Cover allowed and denied outcomes under the same policy.

The first ten rows map to [OWASP API Security Top 10, 2023 edition](https://owasp.org/API-Security/editions/2023/en/0x11-t10/). Select relevant rows and add the applicable transport checks. This mapping is not a certification.

| # | Control | Review | Evidence to verify |
| --- | --- | --- | --- |
| 1 | API1:2023 · Object access | Trace owner and tenant checks on every read, update, deletion and nested or bulk lookup. | Wrong-owner and cross-tenant fixtures return no restricted data, counts or partial side effects. The legitimate operation succeeds. |
| 2 | API2:2023 · Authentication | Review credential verification, intended issuer and audience, expiry, revocation, recovery and session lifecycle. | Unauthenticated, expired and revoked identities fail before protected processing using the configured authentication flow. |
| 3 | API3:2023 · Field permissions | Compare allowed input and output fields by role, including nested objects, server-controlled properties and exports. | Restricted fields are neither accepted for change nor exposed in responses or errors. |
| 4 | API4:2023 · Resource use | Review body and file limits, pagination, query cost, CPU, timeout, concurrency and provider budgets. | A bounded test report shows rejection or deferral before expensive work with quota accounting preserved. |
| 5 | API5:2023 · Function permissions | Trace privileged operations across alternative methods, versions, batch endpoints and internal calls. | A lower role cannot perform a privileged action even when it owns the record. |
| 6 | API6:2023 · Business abuse | Identify sensitive workflows such as invite, reservation, purchase and comment submission. Review policy-specific limits and duplicate handling. | Repeated or concurrent requests cannot exceed the business rule. Legitimate use remains available. |
| 7 | API7:2023 · Outbound destinations | Inspect authorization of user-influenced destinations, redirect handling, allowed protocols and network restrictions. | Existing denial assertions show requests stay within the permitted service boundaries at every hop. |
| 8 | API8:2023 · Configuration | Review transport, CORS, credentials, permitted methods, content types, error handling, debug surfaces and cache policy. | Approved configuration and response samples demonstrate the intended exposure for success and failure paths. |
| 9 | API9:2023 · Inventory | Reconcile active routes, schema versions, hosts, deprecated handlers, preview environments and assigned owners. | The deployed inventory matches the approved contract. Missing deployment evidence leaves that claim open. |
| 10 | API10:2023 · External responses | Check trust in partner and downstream data, schema, size limits, timeouts, fallback and identity propagation. | A malformed or failed provider response cannot grant access or cause unintended writes or unbounded retries. |
| 11 | GraphQL | Inspect field resolvers, nested data loaders, tenant cache keys, aliases, batching and complexity limits. | Current fixtures cover direct and nested field access across identities. A protected top-level resolver alone is insufficient. |
| 12 | Webhooks | Check sender authenticity, signed content, timestamp policy, duplicate events, tenant binding and out-of-order delivery. | Invalid and duplicate callbacks produce no unauthorized or repeated effect. Legitimate retries converge on the expected state. |
| 13 | WebSocket and subscriptions | Check handshake authentication, origin where applicable, channel membership, message permissions, expiry and rate limits. | A revoked or unrelated actor cannot publish, receive or retain access after the policy takes effect. |
| 14 | Contract, RPC and retries | Match service identity and version, allowed messages, streaming limits, deadlines, idempotency and cancellation on both ends. | A client retry after timeout cannot duplicate an irreversible effect. Producer and consumer agree on permitted fields. |

## Correction and recheck

A green HTTP status test says little about the body or side effects. Review assertions on protected fields, persisted state and downstream actions. For a confirmed unauthorized read or write, retain a required finding through a fresh recheck on the affected operation.

For an exposed nested field, enforce the field policy where the response is assembled. Require evidence for both direct and nested reads and for permitted and restricted roles. Recheck affected cached copies separately.

Consult OWASP guidance for [REST](https://cheatsheetseries.owasp.org/cheatsheets/REST_Security_Cheat_Sheet.html), [GraphQL](https://cheatsheetseries.owasp.org/cheatsheets/GraphQL_Cheat_Sheet.html) and [WebSocket](https://cheatsheetseries.owasp.org/cheatsheets/WebSocket_Security_Cheat_Sheet.html).
