# Docker, Kubernetes, cloud and delivery pipelines

Use for image, infrastructure, CI/CD and cloud boundaries. Match account alias, environment, region, cluster, namespace, artifact digest and policy version where applicable. Separate intended settings, approved build evidence and effective deployment. Apply [web delivery checks](deployment.md) when relevant. Never apply a plan, log in to a control plane, trigger a build or deploy from this review.

| # | Control | Review | Evidence to verify |
| --- | --- | --- | --- |
| 1 | Image provenance | Identify base and final image sources, verified digests, build inputs and target architecture. | The shipped digest matches the reviewed build and provenance evidence. A tag alone cannot prove identity. |
| 2 | Build secrets | Inspect Docker context exclusions, secret mounts, arguments, intermediate layers, cache exports and logs. | Only approved secret references reach build steps. Artifacts, history and exported caches exclude credential values. |
| 3 | Runtime identity | Review effective user, capabilities, privilege escalation, host namespace access, mounted sockets and writable paths. | Matching runtime policy limits privilege and write access to stated needs. Exceptions include a documented owner. |
| 4 | Artifact coverage | Compare final packages, OS and application inventory, report date, supported platforms and exceptions. | Advisory or signature coverage matches the final artifact, including each shipped architecture. A builder-only report is insufficient. |
| 5 | Kubernetes identities | Check service account selection, token projection, automount, RBAC bindings, aggregation and namespace scope. | Effective permission evidence covers the workload identity and excludes unnecessary cluster-wide privileges. |
| 6 | Pod policy | Inspect admission settings and exemptions, security contexts, host paths, seccomp and resource requests or limits. | Approved admission results show disallowed settings rejected and intended workloads admitted. Audit-only mode stays distinct. |
| 7 | Network isolation | Review ingress, service types, load balancers, outbound policy, namespaces, DNS and the actual enforcement provider. | Current evidence shows intended traffic works and disallowed paths are denied. Policy files alone cannot establish enforcement. |
| 8 | Cloud IAM | Inspect workload identity federation, trust conditions, permissions, secret access and temporary credential scope. | The approved workload gets only required operations in the intended account. Untrusted jobs cannot assume the release identity. |
| 9 | Storage and keys | Check public access exceptions, encryption, key access, rotation, backup copies and removal policy. | Sensitive objects stay private across originals, versions and backups. Public static content is intentionally scoped. |
| 10 | Infrastructure as code | Review Terraform plan scope, provider pins, module sources, state backend, locks, retention and access to plans. | Redaction in output does not establish that state is safe. Confirm restrictions on stored plans, state and copies. |
| 11 | CI trust | Map triggers, fork permissions, untrusted metadata, allowed actions, checkout context and job token permissions. | An untrusted contribution cannot receive deployment credentials or modify privileged artifacts. Verify through approved workflow evidence. |
| 12 | Promotion | Review environment approvals, artifact integrity, separation between test and release, and rollback identity. | The reviewed immutable artifact is the deployed one. No unapproved rebuild or cross-environment promotion occurs. |
| 13 | Operations | Check audit trails, access to logs, retention, resource ceilings, alert routing and sensitive field removal. | A redacted sample demonstrates accountable changes and failures without secrets or private request bodies. |
| 14 | Recovery | Inspect documented failure handling, backup coverage, restoration rehearsal and rollback of incompatible changes. | A dated approved rehearsal covers the affected data and service. A rollback description alone does not verify recovery. |

## Correction and recheck

A clean image report and an unverified cluster identity are independent results. Recheck the workload using the deployed digest and effective policy evidence. Name the deployment owner for missing evidence.

For a privileged workload, have the deployment owner narrow its identity and effective permissions. Recheck the deployed bindings and permitted operations. If the artifact digest changes, refresh the inventory and report for that digest.

Consult [Docker build secrets](https://docs.docker.com/build/building/secrets/), [Kubernetes security](https://kubernetes.io/docs/concepts/security/security-checklist/), [GitHub Actions](https://docs.github.com/en/actions/reference/security/secure-use), [Terraform sensitive data](https://developer.hashicorp.com/terraform/language/manage-sensitive-data) and the [AWS security pillar](https://docs.aws.amazon.com/wellarchitected/latest/security-pillar/welcome.html).
