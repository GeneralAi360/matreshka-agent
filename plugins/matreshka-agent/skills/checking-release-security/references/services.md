# Go, Ruby on Rails, JVM and .NET services

Use only the technology and operations present in this service. Map the actual framework, entry points, process identity, deployed artifact and resolved packages. Apply [API](api.md) or [database](databases.md) controls for affected shared boundaries. Keep separate results for different services on the same runtime. Use [current offline evidence](../SKILL.md#evidence-and-authority).

| # | Control | Review | Evidence to verify |
| --- | --- | --- | --- |
| 1 | Entrypoints | Map Go router groups and handler wrapping, Rails routes and controller filters, Spring security chains or ASP.NET middleware and endpoint metadata. | Inventory and current tests cover alternate mounts and intentionally public routes. |
| 2 | Authentication | Trace principal establishment through Go request context, Rails session or token, JVM security context or .NET authentication scheme. | Credentials for the wrong audience, expired sessions and absent identities are denied on protected actions. |
| 3 | Authorization | Review Go service checks, Rails policy scopes, Spring method permissions and .NET resource-based authorization after loading the object. | A valid identity cannot read or change a different tenant's object. Role checks alone do not settle ownership. |
| 4 | Binding | Inspect Go JSON decoding into request types, Rails strong parameters, JVM binding targets and .NET input models. | Client fields cannot change protected ownership, price or role through nested or bulk updates. |
| 5 | Serialization | Review Go exported fields and JSON tags, Rails serializers, JVM response projections and .NET DTOs. | Redacted actual responses omit internal fields and sensitive relationships, including errors. |
| 6 | Templates | Inspect Go HTML template contexts, Rails safe-marking helpers, JVM views and Razor raw output. | User-controlled markup stays inert and valid content renders as intended. |
| 7 | Sessions and forms | Match antiforgery controls, cookie protections, allowed origins and session renewal to the actual authentication method. | Unauthorized browser writes fail and session changes do not preserve old access. |
| 8 | Parsing | Check archive handling, object deserialization, XML settings and content-type restrictions for the chosen libraries. | Unknown formats, unsupported types and excessive input sizes fail before expensive or unsafe processing. |
| 9 | Persistence | Trace SQL binding, Rails scopes, JPA repository queries, Entity Framework projections and raw-query exceptions. | Tenant scoping is preserved in joins, direct queries and exports under the application role. |
| 10 | Files and destinations | Review file APIs, attachment delivery, storage paths, redirects, outbound clients and process execution. | Only authorized resources and approved destinations are available to each principal. |
| 11 | Concurrency | Inspect Go contexts and goroutines, Rails background jobs, JVM executors and .NET tasks for cancellation, deadlines and identity isolation. | A cancelled task releases resources. Worker reuse cannot carry another caller's privileges. |
| 12 | Failures | Trace Go error returns, Rails exception handling, JVM filters and .NET exception middleware through transaction boundaries. | A rejected or partial request leaves no unauthorized effect or sensitive error output. |
| 13 | Artifact identity | Match Go modules and replacements, Gemfile.lock, Maven or Gradle resolution, NuGet versions and published runtime targets. | Current reports cover actual packaged versions. Distinguish a package match from an evidenced reachable path. |
| 14 | Production settings | Inspect debug endpoints, management ports, proxy trust, secret sources, transport and logging for the deployed profile. | Current evidence matches the production entry point and runtime rather than a test configuration. |

## Correction and recheck

A covered Spring HTTP route does not by itself verify the same action reached through an asynchronous consumer. Recheck both entry points against the same service invariant and retain separate gaps.

For missing consumer authorization, have the service owner enforce caller and tenant checks before protected work. Verify denial without a side effect and preserve the approved consumer path in the matching runtime.

Consult [Go security](https://go.dev/doc/security/best-practices), [Rails security](https://guides.rubyonrails.org/security.html), [Spring authorization](https://docs.spring.io/spring-security/reference/servlet/authorization/index.html) and [ASP.NET Core resource authorization](https://learn.microsoft.com/en-us/aspnet/core/security/authorization/resourcebased).
