from __future__ import annotations

import json
import re
import shutil
import subprocess


def github_status() -> dict[str, object]:
    gh = shutil.which("gh")
    if gh is None:
        return {
            "connected": False,
            "host": "github.com",
            "login": None,
            "reason": "GitHub CLI is not available to the backend process.",
        }
    try:
        result = subprocess.run(
            [gh, "auth", "status", "--hostname", "github.com"],
            check=False,
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return {
            "connected": False,
            "host": "github.com",
            "login": None,
            "reason": "GitHub CLI authentication could not be checked.",
        }
    if result.returncode != 0:
        return {
            "connected": False,
            "host": "github.com",
            "login": None,
            "reason": "GitHub CLI is not authenticated.",
        }
    login_match = re.search(r"Logged in to github\.com account ([^\s]+)", result.stdout)
    login = login_match.group(1) if login_match else None
    return {
        "connected": bool(login),
        "host": "github.com",
        "login": str(login) if login else None,
        "reason": None if login else "GitHub CLI authentication is not active.",
    }


def github_repositories() -> list[dict[str, object]]:
    gh = shutil.which("gh")
    if gh is None:
        return []
    try:
        result = subprocess.run(
            [gh, "repo", "list", "--limit", "100", "--json",
             "name,owner,defaultBranchRef,isPrivate,url,updatedAt"],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode != 0:
        return []
    try:
        rows = json.loads(result.stdout)
    except json.JSONDecodeError:
        return []
    if not isinstance(rows, list):
        return []
    repositories: list[dict[str, object]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        owner = row.get("owner")
        owner_login = owner.get("login") if isinstance(owner, dict) else None
        branch = row.get("defaultBranchRef")
        branch_name = branch.get("name") if isinstance(branch, dict) else None
        name = row.get("name")
        if not isinstance(owner_login, str) or not isinstance(name, str):
            continue
        repositories.append(
            {
                "full_name": f"{owner_login}/{name}",
                "name": name,
                "owner": owner_login,
                "private": bool(row.get("isPrivate")),
                "default_branch": str(branch_name) if branch_name else None,
                "url": str(row.get("url", "")),
                "updated_at": str(row.get("updatedAt", "")),
            }
        )
    return repositories


def github_branches(owner: str, repo: str) -> list[dict[str, object]]:
    if not owner.replace("-", "").replace("_", "").replace(".", "").isalnum():
        raise ValueError("Invalid repository owner")
    if not repo.replace("-", "").replace("_", "").replace(".", "").isalnum():
        raise ValueError("Invalid repository name")
    gh = shutil.which("gh")
    if gh is None:
        return []
    try:
        result = subprocess.run(
            [gh, "api", f"repos/{owner}/{repo}/branches", "--paginate",
             "--jq", ".[] | {name: .name, protected: .protected}"],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode != 0:
        return []
    branches: list[dict[str, object]] = []
    for line in result.stdout.splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict) and isinstance(row.get("name"), str):
            branches.append(
                {"name": row["name"], "protected": bool(row.get("protected"))}
            )
    return branches
