from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path


def _github_token() -> str | None:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    return token if token else None


def _github_headers() -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "DEVFORGE-AI",
    }
    token = _github_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _github_rest(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: int = 15,
) -> dict[str, object] | list[object]:
    request = urllib.request.Request(
        url,
        headers=headers or _github_headers(),
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        return {}


def github_status() -> dict[str, object]:
    gh = shutil.which("gh")
    if gh is not None:
        try:
            result = subprocess.run(
                [gh, "auth", "status", "--hostname", "github.com"],
                check=False,
                capture_output=True,
                text=True,
                timeout=15,
            )
        except (OSError, subprocess.SubprocessError):
            result = None
        if result is not None and result.returncode == 0:
            login_match = re.search(
                r"Logged in to github\.com account ([^\s]+)", result.stdout
            )
            login = login_match.group(1) if login_match else None
            return {
                "connected": bool(login),
                "host": "github.com",
                "login": str(login) if login else None,
                "reason": None if login else "GitHub CLI authentication is not active.",
            }

    token = _github_token()
    if token:
        payload = _github_rest(
            "https://api.github.com/user",
            headers=_github_headers(),
        )
        login = payload.get("login") if isinstance(payload, dict) else None
        if isinstance(login, str) and login:
            return {
                "connected": True,
                "host": "github.com",
                "login": login,
                "reason": None,
            }
        return {
            "connected": False,
            "host": "github.com",
            "login": None,
            "reason": "GitHub REST authentication is unavailable.",
        }
    return {
        "connected": False,
        "host": "github.com",
        "login": None,
        "reason": "No authorized GitHub credential is available to the backend process.",
    }


def github_repositories() -> list[dict[str, object]]:
    gh = shutil.which("gh")
    if gh is not None:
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
            result = None
        if result is not None and result.returncode == 0:
            try:
                rows = json.loads(result.stdout)
            except json.JSONDecodeError:
                rows = []
            if isinstance(rows, list):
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

    if not _github_token():
        return []
    rows = _github_rest(
        "https://api.github.com/user/repos?per_page=100&sort=updated&affiliation=owner,collaborator,organization_member"
    )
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
    if gh is not None:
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
            result = None
        if result is not None and result.returncode == 0:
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

    rows = _github_rest(
        f"https://api.github.com/repos/{owner}/{repo}/branches?per_page=100"
    )
    if isinstance(rows, list):
        branches: list[dict[str, object]] = []
        for row in rows:
            if isinstance(row, dict) and isinstance(row.get("name"), str):
                branches.append(
                    {"name": row["name"], "protected": bool(row.get("protected"))}
                )
        if branches:
            return branches

    git = shutil.which("git")
    if git is not None:
        try:
            result = subprocess.run(
                [
                    git,
                    "ls-remote",
                    "--heads",
                    f"https://github.com/{owner}/{repo}.git",
                ],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        except (OSError, subprocess.SubprocessError):
            return []
        if result.returncode == 0:
            branches = []
            for line in result.stdout.splitlines():
                parts = line.split("\t")
                if len(parts) == 2 and parts[1].startswith("refs/heads/"):
                    branches.append(
                        {
                            "name": parts[1].removeprefix("refs/heads/"),
                            "protected": False,
                        }
                    )
            return branches
    if not isinstance(rows, list):
        return []
    branches: list[dict[str, object]] = []
    for row in rows:
        if isinstance(row, dict) and isinstance(row.get("name"), str):
            branches.append(
                {"name": row["name"], "protected": bool(row.get("protected"))}
            )
    return branches


def clone_github_repository(
    owner: str,
    repo: str,
    branch: str,
    target: Path,
) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", owner):
        raise ValueError("Invalid repository owner")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", repo):
        raise ValueError("Invalid repository name")
    if (
        not re.fullmatch(r"[A-Za-z0-9_./-]+", branch)
        or ".." in branch
        or branch.startswith("/")
        or branch.startswith("-")
    ):
        raise ValueError("Invalid branch name")
    gh = shutil.which("gh")
    if target.exists():
        raise FileExistsError("Clone target already exists")
    if gh is not None:
        try:
            result = subprocess.run(
                [
                    gh,
                    "repo",
                    "clone",
                    f"{owner}/{repo}",
                    str(target),
                    "--",
                    "--branch",
                    branch,
                ],
                check=False,
                capture_output=True,
                text=True,
                timeout=300,
            )
        except subprocess.TimeoutExpired as error:
            raise TimeoutError("Repository clone timed out") from error
        except (OSError, subprocess.SubprocessError) as error:
            raise RuntimeError("Repository clone failed") from error
        if result.returncode != 0:
            raise RuntimeError("Repository clone failed")
        return

    url = f"https://github.com/{owner}/{repo}.git"
    env = os.environ.copy()
    token = _github_token()
    askpass: Path | None = None
    if token:
        with tempfile.NamedTemporaryFile(
            mode="w",
            prefix=".devforge-git-askpass-",
            suffix=".sh",
            dir=target.parent,
            delete=False,
        ) as script:
            script.write(
                "#!/bin/sh\n"
                'case \"$1\" in\n'
                '  *Username*) printf \"%s\" \"x-access-token\" ;; \n'
                '  *) printf \"%s\" \"$DEVFORGE_GIT_PASSWORD\" ;; \n'
                "esac\n"
            )
            askpass = Path(script.name)
        askpass.chmod(0o700)
        env["GIT_ASKPASS"] = str(askpass)
        env["GIT_TERMINAL_PROMPT"] = "0"
        env["DEVFORGE_GIT_PASSWORD"] = token
        env["GITHUB_TOKEN"] = token
    try:
        try:
            result = subprocess.run(
                [
                    "git",
                    "clone",
                    "--depth",
                    "1",
                    "--branch",
                    branch,
                    url,
                    str(target),
                ],
                check=False,
                capture_output=True,
                text=True,
                timeout=300,
                env=env,
            )
        except subprocess.TimeoutExpired as error:
            raise TimeoutError("Repository clone timed out") from error
        if result.returncode != 0:
            raise RuntimeError("Repository clone failed")
    finally:
        if askpass is not None:
            askpass.unlink(missing_ok=True)
