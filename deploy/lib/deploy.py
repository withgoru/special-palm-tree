"""Pull-based deploy, run as root by spt-deploy.service.

Installed to /usr/local/lib/spt by install.sh and never updated from main by itself.
Root runs no file of the checked-out repository: git, npm and uv run as spt-build,
migrations and the API as spt-app. Runs on Debian's Python 3.11, standard library only.
"""

import fcntl
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

REPO = "withgoru/special-palm-tree"
CLONE_URL = f"https://github.com/{REPO}.git"
CHECKS_URL = (
    f"https://api.github.com/repos/{REPO}/commits/{{sha}}/check-runs?per_page=100"
)
PING_URL = "http://127.0.0.1:8000/api/ping"
# The CI jobs that must succeed. Check runs of other apps are ignored.
REQUIRED_CHECKS = ("backend", "frontend")
CHECKS_APP = "github-actions"
# A failed commit is retried this often (network errors), then left until main moves.
MAX_ATTEMPTS = 3
# Pre-migration copies must be gone within 30 days; one day of margin.
DB_COPY_MAX_AGE = 29 * 86400
# Only what a CSP needs: nothing that could end the quoted string in the Caddy config.
CSP_PATTERN = re.compile(r"[A-Za-z0-9 ;:'=+/.*_-]+")
SHA_PATTERN = re.compile(r"[0-9a-f]{40}")
SITE_KEY_PATTERN = re.compile(r"[A-Za-z0-9_-]*")


class DeployError(Exception):
    pass


@dataclass(frozen=True)
class Paths:
    releases: Path = Path("/opt/spt/releases")
    current: Path = Path("/opt/spt/current")
    state: Path = Path("/var/lib/spt-deploy")
    database: Path = Path("/var/lib/spt/app.db")
    db_copies: Path = Path("/var/lib/spt-predeploy")
    build_home: Path = Path("/var/lib/spt-build")
    python: Path = Path("/opt/spt/python")
    lib: Path = Path("/usr/local/lib/spt")
    app_env: Path = Path("/etc/spt/app.env")


def ci_passed(payload: Mapping[str, Any], sha: str) -> bool:
    """True only if every required CI job ran for this commit and all runs succeeded."""
    runs = cast("list[dict[str, Any]]", payload.get("check_runs") or [])
    for name in REQUIRED_CHECKS:
        found = [
            run
            for run in runs
            if run.get("name") == name
            and run.get("head_sha") == sha
            and cast("dict[str, str]", run.get("app") or {}).get("slug") == CHECKS_APP
        ]
        if not found or any(
            run.get("status") != "completed" or run.get("conclusion") != "success"
            for run in found
        ):
            return False
    return True


def read_csp(headers_file: Path) -> str:
    """The CSP line that the frontend build wrote. The file is untrusted input."""
    try:
        fd = os.open(headers_file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as file:
            if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                raise DeployError("headers_not_a_file")
            text = file.read(65536).decode("ascii")
    except (OSError, UnicodeDecodeError) as error:
        raise DeployError("headers_unreadable") from error
    for line in text.splitlines():
        name, _, value = line.strip().partition(":")
        value = value.strip()
        if name == "Content-Security-Policy":
            if "script-src" not in value or not CSP_PATTERN.fullmatch(value):
                break
            return value
    raise DeployError("headers_bad_csp")


def read_site_key(app_env: Path) -> str:
    """The public Turnstile site key, which the frontend build puts in the page."""
    try:
        lines = app_env.read_text().splitlines()
    except FileNotFoundError:
        return ""
    value = ""
    for line in lines:
        name, _, rest = line.partition("=")
        if name == "TURNSTILE_SITE_KEY":
            value = rest.strip()
    if not SITE_KEY_PATTERN.fullmatch(value):
        raise DeployError("bad_site_key")
    return value


def caddy_headers(csp: str) -> str:
    return (
        "header {\n"
        "\tdefer\n"
        f'\tContent-Security-Policy "{csp}"\n'
        "\tX-Content-Type-Options nosniff\n"
        "\tReferrer-Policy no-referrer\n"
        "}\n"
    )


def check_static(release: Path) -> None:
    """Caddy serves this folder, so it must not link to anything outside it."""
    build = release / "frontend" / "build"
    if (
        build.resolve() != release.resolve() / "frontend" / "build"
        or not build.is_dir()
    ):
        raise DeployError("static_not_a_directory")
    for path in build.rglob("*"):
        mode = path.lstat().st_mode
        if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
            raise DeployError("static_has_special_file")


class System:
    """Everything that touches the machine; tests replace it."""

    def __init__(self, paths: Paths) -> None:
        self.paths = paths

    def _run(self, argv: Sequence[str]) -> str:
        env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "GIT_TERMINAL_PROMPT": "0"}
        try:
            done = subprocess.run(  # noqa: S603
                argv, check=True, stdout=subprocess.PIPE, text=True, cwd="/", env=env
            )
        except (OSError, subprocess.CalledProcessError) as error:
            raise DeployError(f"command_failed:{Path(argv[0]).name}") from error
        return done.stdout

    def main_sha(self) -> str:
        out = self._run(["/usr/bin/git", "ls-remote", CLONE_URL, "refs/heads/main"])
        return out.split()[0] if out.split() else ""

    def check_runs(self, sha: str) -> Mapping[str, Any]:
        request = urllib.request.Request(  # noqa: S310
            CHECKS_URL.format(sha=sha),
            headers={"Accept": "application/vnd.github+json", "User-Agent": "deploy"},
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310
                return json.load(response)
        except (OSError, ValueError) as error:
            raise DeployError("checks_unavailable") from error

    def _sandboxed(
        self,
        user: str,
        argv: Sequence[str],
        cwd: Path,
        env: Mapping[str, str],
        properties: Sequence[str],
    ) -> None:
        # A transient unit: its whole cgroup is killed when it ends.
        command = ["/usr/bin/systemd-run", "--wait", "--pipe", "--quiet", "--collect"]
        common = [
            f"User={user}",
            "NoNewPrivileges=yes",
            "ProtectSystem=strict",
            "ProtectHome=yes",
            "PrivateTmp=yes",
            "PrivateDevices=yes",
        ]
        for item in [*common, *properties]:
            command += ["-p", item]
        command += [f"--setenv={key}={value}" for key, value in env.items()]
        command += [f"--working-directory={cwd}", "--", *argv]
        sys.stdout.write(self._run(command))
        sys.stdout.flush()

    def build(self, release: Path, sha: str) -> None:
        paths = self.paths
        env = {
            "HOME": str(paths.build_home),
            "PATH": "/opt/spt/node/bin:/usr/local/bin:/usr/bin:/bin",
            "GIT_TERMINAL_PROMPT": "0",
            "NODE_OPTIONS": "--max-old-space-size=768",
            "UV_PYTHON_INSTALL_DIR": str(paths.python),
            "UV_PYTHON_PREFERENCE": "only-managed",
            "UV_PYTHON_DOWNLOADS": "never",
            # No hard links into the build user's cache: seal() changes owners.
            "UV_LINK_MODE": "copy",
            # Without it the build works, and the login screen cannot ask for codes.
            "VITE_TURNSTILE_SITE_KEY": read_site_key(paths.app_env),
        }
        properties = [
            "MemoryMax=700M",
            "MemorySwapMax=1G",
            "TasksMax=256",
            "CPUWeight=30",
            "OOMScoreAdjust=500",
            "RuntimeMaxSec=900",
            "UMask=0022",
            f"ReadWritePaths={release} {paths.build_home}",
            f"InaccessiblePaths=-/etc/spt/secrets.env -{paths.database.parent} "
            f"-{paths.db_copies} -{paths.state}",
        ]
        steps = [
            (release, ["git", "init", "--quiet"]),
            (release, ["git", "fetch", "--quiet", "--depth=1", CLONE_URL, sha]),
            (release, ["git", "checkout", "--quiet", "--detach", sha]),
            (release / "frontend", ["npm", "ci", "--no-audit", "--no-fund"]),
            (release / "frontend", ["npm", "run", "build"]),
            (
                release / "backend",
                ["uv", "sync", "--locked", "--no-dev", "--python", "3.14"],
            ),
        ]
        for cwd, argv in steps:
            self._sandboxed("spt-build", ["/usr/bin/env", *argv], cwd, env, properties)

    def prepare(self, release: Path) -> None:
        release.mkdir(mode=0o755)
        shutil.chown(release, "spt-build", "spt-build")

    def seal(self, release: Path) -> None:
        """Hand the built tree to root. Neither chown nor chmod -R follows links."""
        self._run(["/bin/chown", "-R", "-P", "root:root", str(release)])
        self._run(["/bin/chmod", "-R", "u-s,g-s,go-w,a+rX", str(release)])

    def _as_app(self, argv: Sequence[str], cwd: Path) -> None:
        paths = self.paths
        env = {
            "DATABASE_PATH": str(paths.database),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        properties = [
            "UMask=0007",
            "RuntimeMaxSec=600",
            f"ReadWritePaths={paths.database.parent} {paths.db_copies}",
            "InaccessiblePaths=-/etc/spt/secrets.env",
        ]
        self._sandboxed("spt-app", argv, cwd, env, properties)

    def copy_db(self, target: Path) -> None:
        script = self.paths.lib / "dbcopy.py"
        argv = [
            "/usr/bin/python3",
            "-I",
            str(script),
            str(self.paths.database),
            str(target),
        ]
        self._as_app(argv, Path("/"))

    def migrate(self, release: Path) -> None:
        python = release / "backend" / ".venv" / "bin" / "python"
        self._as_app([str(python), "src/migrate.py"], release / "backend")

    def restart(self) -> None:
        self._run(["/bin/systemctl", "restart", "spt-api.service"])
        self._run(["/bin/systemctl", "reload", "caddy.service"])

    def healthy(self) -> bool:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for _ in range(30):
            try:
                with opener.open(PING_URL, timeout=2) as response:
                    if json.load(response) == {"status": "ok"}:
                        return True
            except (OSError, ValueError):
                pass
            time.sleep(1)
        return False


class Deployer:
    def __init__(self, paths: Paths, system: System) -> None:
        self.paths = paths
        self.system = system

    def _load(self) -> dict[str, Any]:
        try:
            return json.loads((self.paths.state / "state.json").read_text())
        except FileNotFoundError:
            return {}

    def _save(self, state: Mapping[str, Any]) -> None:
        temporary = self.paths.state / "state.json.tmp"
        temporary.write_text(json.dumps(state))
        os.replace(temporary, self.paths.state / "state.json")

    def _point(self, name: str) -> None:
        """Switch `current` in one rename."""
        temporary = self.paths.current.with_name("current.tmp")
        temporary.unlink(missing_ok=True)
        temporary.symlink_to(self.paths.releases / name)
        os.replace(temporary, self.paths.current)

    def _pointed(self) -> str:
        return Path(os.readlink(self.paths.current)).name

    def _activate(self, name: str) -> bool:
        self._point(name)
        try:
            self.system.restart()
        except DeployError:
            return False
        return self.system.healthy()

    def prune_db_copies(self, keep: Path | None = None) -> None:
        """Delete old copies and, after a successful deploy, all but `keep`."""
        for path in self.paths.db_copies.iterdir():
            age = time.time() - path.lstat().st_mtime
            if age > DB_COPY_MAX_AGE or (keep is not None and path != keep):
                if not stat.S_ISDIR(path.lstat().st_mode):
                    path.unlink()

    def _prune_releases(self, keep: set[str]) -> None:
        for path in self.paths.releases.iterdir():
            if path.name not in keep and SHA_PATTERN.fullmatch(path.name):
                shutil.rmtree(path)

    def run(self) -> str:
        self.prune_db_copies()
        state = self._load()
        deployed = state.get("current", "none")
        if self._pointed() != deployed:
            # A run died between switching and recording: go back to the good release.
            self._activate(deployed)
        sha = self.system.main_sha()
        if not SHA_PATTERN.fullmatch(sha):
            raise DeployError("bad_main_sha")
        if sha == deployed:
            return "deploy status=current"
        failed = cast("dict[str, Any]", state.get("failed") or {})
        attempts = failed.get("attempts", 0) if failed.get("sha") == sha else 0
        if attempts >= MAX_ATTEMPTS:
            return f"deploy status=skipped reason=failed_before sha={sha}"
        if not ci_passed(self.system.check_runs(sha), sha):
            return f"deploy status=waiting reason=ci_not_successful sha={sha}"
        # Recorded first, so a run that is killed (out of memory, reboot) still counts.
        state["failed"] = {"sha": sha, "attempts": attempts + 1}
        self._save(state)
        self._deploy(sha, state, deployed)
        return f"deploy status=ok sha={sha}"

    def _deploy(self, sha: str, state: dict[str, Any], deployed: str) -> None:
        release = self.paths.releases / sha
        if release.exists():
            shutil.rmtree(release)
        try:
            self.system.prepare(release)
            self.system.build(release, sha)
            self.system.seal(release)
            check_static(release)
            # Only needed to build. check_static saw that frontend/ is no link.
            shutil.rmtree(release / "frontend" / "node_modules", ignore_errors=True)
            csp = read_csp(release / "frontend" / "build" / "_headers")
            (release / "headers.caddy").unlink(missing_ok=True)
            (release / "headers.caddy").write_text(caddy_headers(csp))
            (release / "headers.caddy").chmod(0o644)
            copy = self.paths.db_copies / f"{time.time_ns()}-{sha}.db"
            self.system.copy_db(copy)
            self.system.migrate(release)
            if not self._activate(sha):
                if not self._activate(deployed):
                    print("deploy status=error reason=previous_release_unhealthy")
                raise DeployError("unhealthy")
        except BaseException:
            if release.exists() and self._pointed() != sha:
                shutil.rmtree(release)
            raise
        state.pop("failed")
        state["previous"] = deployed
        state["current"] = sha
        self._save(state)
        self._prune_releases({sha, deployed})
        self.prune_db_copies(keep=copy)

    def retry(self) -> str:
        """Forget a failed or rolled-back commit; the next run tries main again."""
        state = self._load()
        state.pop("failed", None)
        self._save(state)
        return "retry status=ok"

    def rollback(self) -> str:
        """Go back one release and hold it until main gets a new commit."""
        state = self._load()
        current, previous = state.get("current"), state.get("previous")
        if not current or not previous or not SHA_PATTERN.fullmatch(previous):
            raise DeployError("no_previous_release")
        if not (self.paths.releases / previous).is_dir():
            raise DeployError("no_previous_release")
        if not self._activate(previous):
            self._activate(current)
            raise DeployError("unhealthy")
        self._save(
            {"current": previous, "failed": {"sha": current, "attempts": MAX_ATTEMPTS}}
        )
        return f"rollback status=ok sha={previous}"


def main(argv: Sequence[str]) -> int:
    if list(argv) not in ([], ["rollback"], ["retry"]):
        print("usage: deploy.py [rollback|retry]")
        return 2
    paths = Paths()
    deployer = Deployer(paths, System(paths))
    with (paths.state / "lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("deploy status=skipped reason=already_running")
            return 1 if argv else 0
        try:
            actions = {"rollback": deployer.rollback, "retry": deployer.retry}
            print(actions[argv[0]]() if argv else deployer.run())
        except DeployError as error:
            print(f"deploy status=error reason={error}")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
