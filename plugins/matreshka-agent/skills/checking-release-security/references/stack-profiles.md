# Select checks per component

## Identify the scope

Use the current change list, nearest owning manifest, workspace definitions, runtime map, deployment inputs and trusted CI coverage. Include both sides of contract changes and every consumer of a changed shared dependency. Track separate rows for separate services even if they share a runtime. Do not infer Node.js hosting from frontend build tooling or production Python from CI scripts.

When local commands are available, run `python3 -I -B <plugin>/scripts/security_profiles.py --plan` from the trusted Matreshka package once per affected component. Supply one object on stdin. Both lists are optional, at least one must contain evidence. Use only scoped relative filenames and public technology labels derived from reviewed manifests, imports, configuration, platform inventory or the agreed design. Never pass file contents, private package names, URLs, credentials or customer records.

```json
{"files":["app/page.tsx","app/api/orders/route.ts"],"technologies":["Next.js","API","Supabase"]}
```

The example suggests browser, JavaScript, API, BaaS and database checks. Add `Node.js` only if that runtime is involved. Plan a separate Python service with its own inputs. For a new project without files, use the confirmed design and reconcile it later. Without `--plan` the original filename array input and profile-only output remain available.

The helper reads no project files. Treat `profiles` and `references` as candidates. Confirm relevant roles and add any missing guides from the table. For `generic`, a positive `unmatchedTechnologies` count, or an unavailable helper, use the same table manually and record uncovered boundaries. A missing name never waives a required check. A tooling dependency cannot establish a production runtime. Only follow references in this trusted package.

## Select the relevant guides

Use common checks below for every component. Read only the guides needed for the affected behavior. Add an API guide for a changed route even without a schema file. Include storage, model or infrastructure rules from the affected service configuration even when no files in that layer changed.

| Scope and example labels | Apply when relevant |
| --- | --- |
| [Browser and rendering](browser.md) · React, Next.js, Vue, Svelte, HTML | UI data, hydration, actions, browser persistence and caches. |
| [Node.js](node.md) · Node.js, Express, NestJS | Server guards, middleware order, jobs, package scripts and resource limits. |
| [Python](python.md) · Django, FastAPI, Flask, Celery | Route and worker identity, binding, output filtering, templates, installed environment. |
| [PHP and Laravel](php-laravel.md) · PHP, Laravel | Policies, model writes, files and queues. Include [WordPress](wordpress-php.md) and [discussion](wordpress-comments.md) when applicable. |
| [Databases](databases.md) · PostgreSQL, MySQL, MongoDB, SQL | Effective role, queries, tenant separation, grants, migrations and recovery. |
| [Managed backends](baas.md) · Supabase, Firebase, Firestore | Direct clients, server privileges, rules, object storage and events. |
| [Infrastructure](infrastructure.md) · Docker, Kubernetes, Terraform, AWS, GCP, Azure, GitHub Actions | Build, delivery, environment, IAM and effective deployment. Include [web delivery](deployment.md) for proxy, HTTPS, runtime and server evidence. |
| [AI applications](ai-applications.md) · LLM, RAG, agents, MCP | Model inputs, retrieval, tenant context, tool permissions, actions, data transfer and spend. |
| [API](api.md) · REST, GraphQL, webhook, WebSocket, gRPC | Affected client and server contracts, including versioned endpoints and third-party consumers. |
| [Other service runtimes](services.md) · Go, Rails, Java, Kotlin, Scala, .NET | Routed and background services, model binding, permissions, state and artifact identity. |
| [Systems and native code](systems.md) · Rust, C, C++ | Parsers, memory and ownership, native interfaces, library and target coverage. |

For example, a worker that retrieves tenant documents and spends a model budget needs the language, data, AI and applicable paid-provider checks. Verify its actual caller and data policy. Do not count a shared proof twice. Use the [control and evidence rules](../SKILL.md#evidence-per-control) to connect results to the dashboard.

## Common checks

- Compare permitted tracked paths and redacted examples against the secret policy. Keep real values out of Git, tests, public variables, builds, logs, error responses and dashboards. Check ignore rules and existing tracking separately. Use names and safe placeholders in `.env.example`. Do not open local secret files or request credentials.
- Trace each protected action from caller to the authoritative data boundary. Check authentication, role, object and tenant permissions, response field selection, cookie/CSRF policy and server-side validation. Inspect negative test assertions for denial and absence of data or side effects. Check failures, retries and partial writes for silent success or weakened protection. Use existing proofs for uploads, privileged accounts, direct database access, paid calls and concurrency-sensitive effects where triggered.
- For changed dependencies, compare manifest, applicable lockfile or resolved inventory, version, source, integrity metadata where available and relevant advisories. Distinguish production and build dependencies. A version range or lockfile alone does not establish advisory coverage. Confirm the actual package manager and supported format. Keep an unresolved or skipped subset visible. For unchanged inventories apply the approved plan and release policy.
- Inspect affected runtime, access, debug and deployment settings. Keep static policy review separate from evidence about a running environment. Use project-approved evidence for tests that need execution.
- For public forms, registration, comments, reviews, uploads or messaging, identify permitted use, moderation, abuse limits and visibility. Verify forbidden submissions and existing content separately, including feeds, APIs and cached copies. A spam match alone cannot establish compromise. Keep permitted feedback working.

## Additional checks by profile

Apply relevant rows together. Listed tools are evidence options, never prerequisites by name. Prefer matching CI reports for tools that might resolve packages, access networks, load plugins or invoke build systems.

| Profile | Inspect in changed code and configuration | Evidence to consider |
| --- | --- | --- |
| `javascript` · Node.js, JS/TS | Check server handlers, middleware coverage, object ownership and API response fields. For browser and Next.js changes inspect client/server data crossing, public environment variables, rendered content, sessions and caching of private data. Check new install scripts as text. | JS/TS CodeQL or vetted Semgrep results, matching npm, pnpm, Yarn or Bun lockfile evidence, OSV. An [npm audit](https://docs.npmjs.com/cli/v11/commands/npm-audit/) can transmit dependency details. Never initiate it under offline authority. |
| `python` · Django, FastAPI, Flask, workers | Check route dependencies and permissions, allowed request/response fields, parameterized queries, safe deserialization, file and process boundaries, debug and exception handling. Check [Django deployment settings](https://docs.djangoproject.com/en/stable/howto/deployment/checklist/) for web delivery. | Python CodeQL or Semgrep results, resolved requirements or relevant lock/inventory plus [pip-audit](https://github.com/pypa/pip-audit#security-model) evidence for that environment. Avoid executing resolution of untrusted requirements. |
| `php` and `wordpress` | Apply the [PHP and WordPress checks](wordpress-php.md). Confirm WordPress from context, including standalone plugins and themes outside `wp-content`. For site reviews and affected changes include [comment abuse](wordpress-comments.md). Review JS or other components separately. | Psalm, WordPress Coding Standards and Composer evidence. Separate plugin inventory and, where relevant, redacted moderation and guest-view evidence. |
| `go` | Check handler authorization, error propagation, request size and timeouts, module replacements, build tags and target platform. | [govulncheck](https://go.dev/doc/security/vuln/) results matching the target and resolved modules. Record reachability separately from package presence. |
| `ruby` | Check permitted parameters, model scoping, output safety, jobs and environment settings. | [Brakeman](https://brakemanscanner.org/) for Rails, supported static rules for other Ruby code, Gemfile.lock advisory evidence. |
| `jvm` · Java, Kotlin, Scala | Check authorization across routes and service calls, binding and serialization, query parameters and configuration profiles. | Language-specific static results plus resolved Maven/Gradle inventory. Confirm analyzer support for the actual language. |
| `dotnet` · .NET | Check endpoint policy, resource ownership, bound model properties, data protection and effective environment settings. | Matching source analysis and NuGet inventory including transitive dependencies. |
| `rust` | Check unsafe boundaries, error handling, input bounds and changed crate sources or features. | Cargo.lock advisory evidence and applicable target-specific static results. |
| `native` · C/C++ | Review boundary checks, lifetime, ownership, size calculations, error paths and compiled dependencies. | Target-specific static results and existing sanitizer CI evidence. |
| `infrastructure` | Inspect CI permissions, secret handling, artifact sources, image pins, runtime identity, exposed services, infrastructure policies and recovery assumptions. | Trusted pipeline configuration and image or infrastructure reports for the exact artifact. Never apply a plan. |
| `web` | Check delivered content, exposed data and relevant web server settings. | Approved response samples and configuration when the delivery boundary is affected. Static HTML alone implies no server runtime. |
| `generic` or another language | Identify the affected trust boundary and apply common checks. Inspect local conventions, inventory and tests. State language-specific coverage gaps. | Use an evidenced equivalent for the exact ecosystem. Record missing required proof as `NOT_RUN`. |

For a Node.js frontend and Python API, check the permitted response fields at the API, the browser's handling of those fields and the contract between them. If only Node.js advisory evidence is current, report that result separately and leave any required Python dependency check open.
