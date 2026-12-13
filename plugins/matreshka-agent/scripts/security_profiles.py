"""Suggest security references from relative filenames and optional stack names.

No checkout access, dependency resolution, imports of project code or scans.
The controller confirms framework, deployment and dependency ownership.
The legacy array input returns only profiles. --plan adds the reading list for
one component without echoing any caller data.
"""
from __future__ import annotations

import json
import sys
from fnmatch import fnmatchcase
from pathlib import PurePosixPath, PureWindowsPath

PATTERNS = {
    "javascript": ("*.js", "*.mjs", "*.cjs", "*.jsx", "*.tsx", "*.ts", "*.mts", "*.cts",
                   "*.vue", "*.svelte", "package.json", "package-lock.json", "npm-shrinkwrap.json",
                   "yarn.lock", "pnpm-lock.yaml", "pnpm-workspace.yaml", "bun.lock", "bun.lockb", ".nvmrc"),
    "python": ("*.py", "*.pyi", "*.pyw", "pyproject.toml", "pylock*.toml", "requirements*.txt",
               "requirements*.in", "poetry.lock", "uv.lock", "pipfile", "pipfile.lock", ".python-version"),
    "php": ("*.php", "*.phtml", "composer.json", "composer.lock", "php.ini", "php-fpm.conf", ".user.ini"),
    "go": ("*.go", "go.mod", "go.sum", "go.work", "go.work.sum"),
    "ruby": ("*.rb", "*.erb", "gemfile", "gemfile.lock", "*.gemspec"),
    "jvm": ("*.java", "*.kt", "*.kts", "*.scala", "pom.xml", "*.gradle", "gradle.lockfile"),
    "dotnet": ("*.cs", "*.fs", "*.vb", "*.csproj", "*.fsproj", "*.vbproj", "packages.lock.json",
               "directory.packages.props"),
    "rust": ("*.rs", "cargo.toml", "cargo.lock"),
    "native": ("*.c", "*.h", "*.cpp", "*.hpp", "*.cc", "*.cxx", "cmakelists.txt"),
    "infrastructure": ("dockerfile", "dockerfile.*", "*.dockerfile", "containerfile", "*.tf", "*.tfvars",
                       "compose*.yaml", "compose*.yml", "docker-compose*.yml", "docker-compose*.yaml"),
    "web": ("*.html", "*.htm", ".htaccess", "httpd.conf", "apache2.conf", "nginx.conf", "caddyfile"),
}

PLAN_PATTERNS = {
    **PATTERNS,
    "browser": ("*.jsx", "*.tsx", "*.vue", "*.svelte", "*.html", "*.htm",
                "next.config.js", "next.config.mjs", "next.config.ts", "nuxt.config.*"),
    "node": ("nest-cli.json",),
    "api": ("openapi.json", "openapi.yaml", "openapi.yml", "swagger.json", "swagger.yaml",
            "swagger.yml", "*.graphql", "*.graphqls", "*.gql"),
    "database": ("*.sql", "schema.prisma", "mongod.conf", "pg_hba.conf", "my.cnf"),
    "baas": ("firebase.json", "firestore.rules", "storage.rules", "database.rules.json"),
}

# Groups are additive. A framework can select several guides. Build tooling
# alone cannot identify the server or distinguish two services in a monorepo.
GUIDES = {
    "browser": "browser", "node": "node", "python": "python", "php": "php-laravel",
    "database": "databases", "baas": "baas", "infrastructure": "infrastructure",
    "ai": "ai-applications", "api": "api", "web": "deployment",
    "go": "services", "ruby": "services", "jvm": "services", "dotnet": "services",
    "rust": "systems", "native": "systems", "wordpress": "wordpress-php",
}

# Accept only exact, public technology labels supplied by the controller.
# Do not infer the use of a provider from an arbitrary substring in a path.
TECHNOLOGIES = {
    "javascript": {"javascript", "js", "typescript", "ts"},
    "browser": {"browser", "react", "react.js", "react-dom", "next", "next.js", "nextjs", "vue", "vue.js",
                "nuxt", "svelte", "sveltekit", "@sveltejs/kit", "angular", "@angular/core"},
    "node": {"node", "nodejs", "node.js", "express", "express.js", "nestjs", "nest.js",
             "@nestjs/core", "fastify", "koa"},
    "python": {"python", "django", "djangorestframework", "fastapi", "flask", "celery"},
    "php": {"php", "laravel", "laravel/framework", "symfony", "symfony/framework-bundle"},
    "wordpress": {"wordpress", "woocommerce"},
    "api": {"api", "rest", "openapi", "graphql", "grpc", "websocket", "webhooks", "webhook",
            "fastapi", "djangorestframework", "express", "express.js", "nestjs", "nest.js",
            "@nestjs/core", "fastify", "koa"},
    "database": {"database", "sql", "postgres", "postgresql", "pg", "mysql", "mysql2", "mariadb",
                 "mongodb", "mongo", "mongoose", "sqlite", "prisma", "@prisma/client"},
    "baas": {"baas", "supabase", "@supabase/supabase-js", "firebase", "firestore", "firebase-admin"},
    "ai": {"ai", "llm", "rag", "openai", "anthropic", "@anthropic-ai/sdk", "langchain",
           "agents", "mcp", "embeddings", "genai", "langgraph", "transformers", "google-genai"},
    "infrastructure": {"infrastructure", "docker", "kubernetes", "k8s", "helm", "terraform",
                       "aws", "gcp", "azure", "cloud", "github actions", "ci/cd"},
    "web": {"web", "html", "apache", "nginx", "cdn", "caddy"},
    "go": {"go", "golang"}, "ruby": {"ruby", "rails", "ruby on rails"},
    "jvm": {"java", "jvm", "kotlin", "scala", "spring", "spring boot"},
    "dotnet": {"dotnet", ".net", "asp.net", "asp.net core", "c#"},
    "rust": {"rust"}, "native": {"native", "c", "c++"},
}


def profiles(paths: list[str], *, detailed: bool = False) -> list[str]:
    if not isinstance(paths, list) or not paths:
        raise ValueError("Expected a nonempty JSON array of scoped filenames")
    selected = set()
    patterns_by_name = PLAN_PATTERNS if detailed else PATTERNS
    for value in paths:
        if (not isinstance(value, str) or not value.strip() or not value.isprintable()
                or PureWindowsPath(value).anchor):
            raise ValueError("Expected a relative filename")
        path = PurePosixPath(value.replace("\\", "/").casefold())
        if not path.name or ".." in path.parts:
            raise ValueError("Expected a scoped filename")
        hits = {name for name, patterns in patterns_by_name.items()
                if any(fnmatchcase(path.name, pattern) for pattern in patterns)}
        if ({"wp-content", "wp-admin", "wp-includes"}.intersection(path.parts)
                or path.name in {"wp-config.php", "wp-settings.php", "wp-load.php", "wp-cli.yml",
                                 "wp-comments-post.php", "wp-trackback.php"}):
            hits.update(("php", "wordpress"))
        if PurePosixPath(".github/workflows") in path.parents or path.name == ".gitlab-ci.yml":
            hits.add("infrastructure")
        if detailed:
            if (path.suffix in {".js", ".jsx", ".ts", ".tsx"} and
                    ("/pages/api/" in f"/{path}" or ("app" in path.parts and path.stem == "route"))):
                hits.add("api")
            if "supabase" in path.parts[:-1]:
                hits.add("baas")
            if path.name in {"kustomization.yaml", "kustomization.yml", "chart.yaml"} or (
                    path.suffix in {".yaml", ".yml"} and {"k8s", "kubernetes", "helm"}.intersection(path.parts)):
                hits.add("infrastructure")
            if path.name == "artisan":
                hits.add("php")
            if path.suffix == ".cshtml" or path.suffix == ".razor":
                hits.update(("dotnet", "web"))
        selected.update(hits or {"generic"})
    return sorted(selected)


def plan(component: dict) -> dict:
    """Return candidate checks, never a pass, for a single scoped component."""
    if not isinstance(component, dict) or component.keys() - {"files", "technologies"}:
        raise ValueError("Expected files and/or technologies")
    files = component.get("files", [])
    names = component.get("technologies", [])
    if not isinstance(files, list) or not isinstance(names, list) or not (files or names):
        raise ValueError("Expected at least one scoped input")
    if not all(isinstance(n, str) and n.strip() and n.isprintable() for n in names):
        raise ValueError("Invalid technology name")
    selected = set(profiles(files, detailed=True)) if files else set()
    labels = {n.strip().casefold() for n in names}
    matched = set()
    for profile, aliases in TECHNOLOGIES.items():
        if labels & aliases:
            selected.add(profile)
            matched.update(labels & aliases)
    if labels - matched:
        selected.add("generic")
    if "wordpress" in selected:
        selected.add("php")
    if "html" in labels:
        selected.add("browser")
    if "node" in selected or labels & (TECHNOLOGIES["browser"] - {"browser"}):
        selected.add("javascript")
    if labels & {"supabase", "@supabase/supabase-js"}:
        selected.add("database")
    guides = {"stack-profiles"} | {GUIDES[p] for p in selected if p in GUIDES}
    if selected & {"infrastructure", "web"}:
        guides.add("deployment")
    if "wordpress" in selected:
        guides.add("wordpress-comments")
    return {"profiles": sorted(selected),
            "references": [f"references/{guide}.md" for guide in sorted(guides)],
            "unmatchedTechnologies": len(labels - matched)}


def unique_keys(pairs: list[tuple]) -> dict:
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Repeated field")
    return data


if __name__ == "__main__":
    try:
        if sys.argv[1:] not in ([], ["--plan"]):
            raise ValueError("Invalid mode")
        data = json.load(sys.stdin, object_pairs_hook=unique_keys)
        print(json.dumps(plan(data) if sys.argv[1:] else {"profiles": profiles(data)}))
    except (ValueError, RecursionError):
        sys.exit("Cannot select security profiles. Supply a filename array or use --plan with one component.")
