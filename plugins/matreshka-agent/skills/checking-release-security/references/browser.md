# Browser, React and Next.js

Use for affected UI data flows, browser storage, static HTML, React, Next.js, Vue and Svelte. Identify the exact rendering mode and runtime for each route. Treat every value sent to the browser as visible to that user, even when CSS hides it. Include [API checks](api.md) for changed server actions and handlers. Select [Node.js](node.md) only for a confirmed Node runtime. Inspect existing artifacts and assertions under the [baseline](../SKILL.md#evidence-and-authority).

| # | Control | Review | Evidence to verify |
| --- | --- | --- | --- |
| 1 | Client boundary | Inspect client entry points, transitive imports and server-only modules, including `'use client'` boundaries. | Matching bundle inventory excludes privileged code and server credentials. |
| 2 | Build configuration | Review `NEXT_PUBLIC_`, `VITE_`, custom substitutions and serialized runtime configuration. Classify values by actual privilege. | Release assets contain only intended public settings. A public identifier alone is no finding. |
| 3 | Server rendering | Inspect HTML, hydration, React Server Component payloads and props passed to client components. Minimize data before serialization. | Redacted payload for a low-privilege user lacks private fields even when the UI ignores them. |
| 4 | Server actions | Check identity, capability and record ownership in each Next.js Server Action or server function, including actions outside the visible UI. | Current denial tests for guest and wrong owner show no mutation. Allowed owner action still works. |
| 5 | Route coverage | Compare client redirects, middleware or proxy matchers with actual protected reads and route handlers. | Existing evidence for direct server access confirms denial independently of navigation. |
| 6 | Shared caching | Inspect static generation, revalidation, CDN keys, per-request caches and user-specific responses. | Separate account and anonymous fixtures cannot receive one another's private responses after a cache hit. |
| 7 | Unsafe rendering | Trace rich text, Markdown, `dangerouslySetInnerHTML`, `v-html` and Svelte `{@html}` to a trusted sanitization policy. | Untrusted formatting stays inert after server rendering and client hydration. Normal formatting survives. |
| 8 | Destinations | Inspect link schemes, return URLs, external image optimizers and redirects at the layer that resolves them. | Existing tests restrict destinations to approved classes including normalized redirects. |
| 9 | Local state | Review local storage, persisted query state, service workers, browser history and drafts across account switches. | After sign-out, previous private content is unavailable in the tested offline and back-navigation flows. |
| 10 | Sessions and writes | Check cookie scope and flags, request origin or CSRF validation for ambient credentials and logout invalidation. | Untrusted origin cannot perform the write. Session expiry clears protected state. |
| 11 | Cross-window messages | For embedded widgets check allowed origins, source windows, message schema and per-action permissions. | Unexpected sources have no effect and only approved response fields leave the page. |
| 12 | Third parties | Review analytics, error reporting, replay tools, referrers and consent boundaries for sensitive fields. | Redacted event samples exclude tokens, private form content and disallowed identifiers. |
| 13 | Delivery | Inspect matching CSP enforcement, frame policy, MIME handling, published source maps and static artifacts. | [Delivery evidence](deployment.md) covers the affected document and assets. Report-only policy stays distinct from enforcement. |
| 14 | Release inputs | Match framework and renderer versions, lockfile, advisory coverage and actual client/server artifacts. | Reports cover both shipped targets. A clean client build cannot clear the server dependency set. |

## Correction and recheck

When a customer receives an admin-only field, have the server owner filter it before serialization. Verify the original view, direct response and cache with customer and administrator evidence. A UI-only change leaves the disclosure open.

Consult [React DOM](https://react.dev/reference/react-dom/components/common), [Next.js data security](https://nextjs.org/docs/app/guides/data-security), [Vue](https://vuejs.org/guide/best-practices/security.html), [Svelte](https://svelte.dev/docs/svelte/@html).
