"""Offline contract checks for component routing, guide coverage and dashboard results."""
from __future__ import annotations

import json
import re
from html import escape
from pathlib import Path

from security_profiles import plan, profiles, unique_keys
from sync_run_state import StateError, apply_progress, incomplete_security, render_summary

# Independent expectations for the extended mode. The old array mode retains
# its original results, including the broad JavaScript category.
CASES = (
    (["src/profile.jsx", "src/menu.tsx"], [], "browser javascript"),
    (["ui/package.json", "pnpm-lock.yaml"], [], "javascript"),
    (["app/page.tsx", "app/api/orders/route.ts"], ["Next.js", "Supabase"],
     "api baas browser database javascript"),
    (["web/pages/api/items.js"], ["node.js"], "api javascript node"),
    (["frontend/package.json"], ["React", "Next.js"], "browser javascript"),
    (["src/App.vue", "app/main.svelte"], [], "browser javascript"),
    (["worker/index.mjs"], ["Node.js", "RAG", "MCP"], "ai javascript node"),
    (["nest-cli.json"], ["@nestjs/core"], "api javascript node"),
    (["index.ts"], ["Express", "PostgreSQL"], "api database javascript node"),
    (["api/app.py"], ["FastAPI", "MongoDB"], "api database python"),
    (["worker/tasks.py"], ["Django", "Celery"], "python"),
    (["app.py"], ["Flask", "REST", "Firebase"], "api baas python"),
    (["artisan", "composer.lock"], ["Laravel", "MySQL"], "database php"),
    (["wp-content/themes/store/view.tsx"], [], "browser javascript php wordpress"),
    (["supabase/migrations/01.sql"], [], "baas database"),
    (["firestore.rules", "storage.rules"], [], "baas"),
    (["K8S\\deploy.yml", "Chart.yaml", "Dockerfile", "cloud/main.tf"], [], "infrastructure"),
    ([".github/workflows/release.yml", "nginx.conf"], [], "infrastructure web"),
    (["public/index.html"], [], "browser web"),
    (["openapi.yaml", "schema.graphql"], [], "api"),
    ([], ["webhook", "WebSocket", "gRPC"], "api"),
    ([], ["AI", "LLM", "OpenAI", "Embeddings", "Agents"], "ai"),
    ([], ["Go", "Rails", "Kotlin", "Spring Boot", "ASP.NET Core"], "dotnet go jvm ruby"),
    ([], ["C", "C++", "Rust"], "native rust"),
    ([], ["WooCommerce"], "php wordpress"),
    ([], ["Docker", "Kubernetes", "AWS", "Azure", "GCP", "GitHub Actions"], "infrastructure"),
    (["backend/main.exs", "frontend/app.tsx"], [], "browser generic javascript"),
)

# The reference names are also stable identifiers in the private proof ledger.
GUIDES = {
    "browser": ("React", "Next.js", "Vue", "Svelte", "hydration"),
    "node": ("Express", "NestJS", "middleware", "job"),
    "python": ("Django", "FastAPI", "Flask", "worker"),
    "php-laravel": ("Laravel", "Mass assignment", "Composer"),
    "databases": ("PostgreSQL", "MySQL", "MongoDB", "BYPASSRLS"),
    "baas": ("Supabase", "Firestore", "Firebase Storage", "server SDK"),
    "infrastructure": ("Docker", "Kubernetes", "Terraform", "IAM", "CI"),
    "ai-applications": ("LLM", "MCP", "retrieval", "provider", "approval"),
    "api": ("OWASP", "GraphQL", "WebSocket", "Webhooks"),
    "services": ("Go", "Rails", "Spring", ".NET"),
    "systems": ("Rust", "C++", "FFI", "ownership"),
}

# Keep these examples independent of the implementation's alias registry.
ROUTES = {
    "Next.js": {"browser"}, "Node.js": {"node"}, "NestJS": {"node", "api"},
    "FastAPI": {"python", "api"}, "Laravel": {"php-laravel"},
    "PostgreSQL": {"databases"}, "Firebase": {"baas"}, "Supabase": {"baas", "databases"},
    "Kubernetes": {"infrastructure", "deployment"}, "RAG": {"ai-applications"},
    "GraphQL": {"api"}, "Rails": {"services"}, "C++": {"systems"},
    "WordPress": {"php-laravel", "wordpress-php", "wordpress-comments"},
}


def check_selection(root: Path, errors: list[str]) -> None:
    covered = set()
    for index, (files, labels, expected) in enumerate(CASES, 1):
        result = plan({"files": files, "technologies": labels})
        if result["profiles"] != expected.split() or result["unmatchedTechnologies"]:
            errors.append(f"profile selection case {index} differs: {result['profiles']}")
        if set(result) != {"profiles", "references", "unmatchedTechnologies"}:
            errors.append("profile selection emitted unexpected data or a verdict")
        covered.update(result["references"])
        for guide in result["references"]:
            if not re.fullmatch(r"references/[a-z-]+\.md", guide) or not (root / guide).is_file():
                errors.append(f"invalid or absent guide in profile case {index}")
    for name in GUIDES:
        if f"references/{name}.md" not in covered:
            errors.append(f"no route to {name}")
    for label, names in ROUTES.items():
        guides = plan({"technologies": [label]})["references"]
        expected_guides = {f"references/{name}.md" for name in names | {"stack-profiles"}}
        if guides != sorted(expected_guides):
            errors.append(f"incorrect reading list for {label}")
    if profiles(["web/app.tsx", "api/main.py"]) != ["javascript", "python"]:
        errors.append("legacy array input changed")
    if plan({"files": ["app/page.tsx"]})["references"] != [
            "references/browser.md", "references/stack-profiles.md"]:
        errors.append("client-only inputs inferred a server")
    unknown = plan({"technologies": ["react", "private-label"], "files": ["private-path/app.tsx"]})
    if (unknown["unmatchedTechnologies"] != 1 or "generic" not in unknown["profiles"]
            or "private-" in json.dumps(unknown)):
        errors.append("unknown profile was silently skipped or echoed")
    for invalid in ({}, [], {"files": []}, {"technologies": "react"}, {"files": None},
                    {"technologies": [""]}, {"technologies": [42]}, {"files": ["../app.ts"]},
                    {"files": ["C:\\tmp\\main.ts"]}, {"files": ["/etc/passwd"]},
                    {"files": ["a\nb"]}, {"files": ["app.js"], "extra": "ignored"}):
        try:
            plan(invalid)
        except ValueError:
            continue
        errors.append("invalid plan accepted")
    try:
        json.loads('{"files":["a.ts"],"files":["b.py"]}', object_pairs_hook=unique_keys)
    except ValueError:
        pass
    else:
        errors.append("duplicate input keys silently dropped a component")


def check_guides(root: Path, errors: list[str]) -> None:
    refs = root / "references"
    index = (refs / "stack-profiles.md").read_text(encoding="utf-8")
    for name, markers in GUIDES.items():
        if f"]({name}.md)" not in index:
            errors.append(f"manual selection missing {name}")
        text = (refs / f"{name}.md").read_text(encoding="utf-8")
        controls = [line.strip("|").split("|") for line in text.splitlines() if re.match(r"^\| \d+ \|", line)]
        if ([row[0].strip() for row in controls] != [str(i) for i in range(1, 15)]
                or any(len(row) != 4 or not all(cell.strip() for cell in row) for row in controls)):
            errors.append(f"{name} needs numbered review and evidence entries")
        for marker in (*markers, "## Correction and recheck"):
            if marker.casefold() not in text.casefold():
                errors.append(f"{name} guide missing {marker}")
        if name in ("api", "ai-applications"):
            labels = [f"API{i}:2023" if name == "api" else f"LLM{i:02d}:2025" for i in range(1, 11)]
            if re.findall(r"(?:API|LLM)\d+:\d{4}", text) != labels:
                errors.append(f"OWASP mapping incomplete for {name}")


def check_dashboard(root: Path, errors: list[str]) -> None:
    event = json.loads((root / "assets/mixed-project-example.json").read_text(encoding="utf-8"))
    state = {"runId": "orders", "verification": "VERIFIED", "deliveryStatus": "COMPLETE"}
    apply_progress(state, event)
    rows = {row["id"]: row for row in state["security"]["checks"]}
    if ([row["status"] for row in rows.values()] != ["PASS", "FAIL", "BLOCKED", "BLOCKED", "PASS", "BLOCKED"]
            or state["verification"] != "PARTIALLY_VERIFIED" or state["deliveryStatus"] != "PARTIALLY_VERIFIED"):
        errors.append("mixed coverage failed to reopen verification with separate results")
        return
    panel = render_summary(state)
    for row in rows.values():
        for key in ("title", "titleEn", "summary", "summaryEn"):
            if escape(row[key]) not in panel:
                errors.append(f"mixed project lacks {key} on the dashboard")

    def recheck(key: str, status: str, ru: str, en: str) -> None:
        old = rows[key]
        updated = {"id": key, "title": old["title"], "titleEn": old["titleEn"],
                   "status": status, "summary": ru, "summaryEn": en}
        apply_progress(state, {"runId": "orders", "expectedRevision": state["progressRevision"],
                               "securityChecks": [updated]})

    try:
        recheck("S-02", "NOT_RUN", "Отчёт не получен.", "Missing report.")
    except StateError:
        pass
    else:
        errors.append("an incomplete recheck cleared a public finding")
    recheck("S-02", "PASS", "Чужой заказ недоступен.", "Access denied to another user's order.")
    current = {row["id"]: row for row in state["security"]["checks"]}
    if (any(current[k] != v for k, v in rows.items() if k != "S-02") or "findings" in current["S-02"]
            or not incomplete_security(state) or "Доступ к чужому заказу" in render_summary(state)):
        errors.append("one successful recheck changed unrelated results or left stale findings")
    recheck("S-03", "PASS", "Проверена роль приложения.", "Application role verified.")
    if not incomplete_security(state):
        errors.append("an ambiguous mandatory result was treated as success")
    recheck("S-04", "PASS", "Подтверждение проверено.", "Approval verified.")
    if (incomplete_security(state) or state["progressRevision"] != 4
            or state["verification"] != "PARTIALLY_VERIFIED" or state["deliveryStatus"] != "PARTIALLY_VERIFIED"):
        errors.append("optional evidence blocked required coverage or automatically completed the release")


def check_profiles(plugin: Path, errors: list[str]) -> None:
    root = plugin / "skills/checking-release-security"
    for check in (check_selection, check_guides, check_dashboard):
        try:
            check(root, errors)
        except (OSError, ValueError, StateError, KeyError, IndexError, TypeError) as exc:
            errors.append(f"{check.__name__} failed: {exc}")


if __name__ == "__main__":
    failures: list[str] = []
    check_profiles(Path(__file__).resolve().parent.parent, failures)
    if failures:
        raise SystemExit("\n".join(failures))
    print(f"PASS: {len(CASES)} plans, {len(ROUTES)} reading lists, {len(GUIDES)} guides and dashboard rechecks")
