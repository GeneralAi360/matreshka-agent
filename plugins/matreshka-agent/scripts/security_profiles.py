"""Suggest security references from scoped relative filenames on stdin.

No checkout access, dependency resolution, imports of project code or scans.
The controller confirms framework, deployment and dependency ownership.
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


def profiles(paths: list[str]) -> list[str]:
    if not isinstance(paths, list) or not paths:
        raise ValueError("Expected a nonempty JSON array of scoped filenames")
    selected = set()
    for value in paths:
        if (not isinstance(value, str) or not value.strip() or not value.isprintable()
                or PureWindowsPath(value).anchor):
            raise ValueError("Expected a relative filename")
        path = PurePosixPath(value.replace("\\", "/").casefold())
        if not path.name or ".." in path.parts:
            raise ValueError("Expected a scoped filename")
        hits = {name for name, patterns in PATTERNS.items()
                if any(fnmatchcase(path.name, pattern) for pattern in patterns)}
        if ({"wp-content", "wp-admin", "wp-includes"}.intersection(path.parts)
                or path.name in {"wp-config.php", "wp-settings.php", "wp-load.php", "wp-cli.yml",
                                 "wp-comments-post.php", "wp-trackback.php"}):
            hits.update(("php", "wordpress"))
        if PurePosixPath(".github/workflows") in path.parents or path.name == ".gitlab-ci.yml":
            hits.add("infrastructure")
        selected.update(hits or {"generic"})
    return sorted(selected)


if __name__ == "__main__":
    try:
        print(json.dumps({"profiles": profiles(json.load(sys.stdin))}))
    except (ValueError, RecursionError):
        sys.exit("Cannot select security profiles. Supply a JSON array of scoped relative filenames.")
