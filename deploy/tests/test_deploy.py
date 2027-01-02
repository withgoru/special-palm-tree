"""Deploy logic against temporary directories and fake GitHub answers."""

import gzip
import io
import json
import os
import re
import sqlite3
import time
import urllib.request
from collections.abc import Mapping, Sequence
from contextlib import closing
from pathlib import Path
from typing import Any

import backup
import deploy
import pytest
from dbcopy import copy_database

OLD = "a" * 40
NEW = "b" * 40
CSP = "script-src 'self' https://example.com 'sha256-ab+/='; base-uri 'none'"


def check(name: str, sha: str = NEW, **changes: Any) -> dict[str, Any]:
    run: dict[str, Any] = {
        "name": name,
        "head_sha": sha,
        "status": "completed",
        "conclusion": "success",
        "app": {"slug": "github-actions"},
    }
    return run | changes


GREEN = {"check_runs": [check("backend"), check("frontend")]}


def test_gate_ignores_other_apps() -> None:
    cloudflare = check(
        "Workers Builds: x", conclusion="failure", app={"slug": "cloudflare"}
    )
    assert deploy.ci_passed({"check_runs": [*GREEN["check_runs"], cloudflare]}, NEW)


@pytest.mark.parametrize(
    "runs",
    [
        [],
        [check("backend")],
        [check("backend"), check("frontend", conclusion="failure")],
        [check("backend"), check("frontend", conclusion="skipped")],
        [check("backend"), check("frontend", status="in_progress", conclusion=None)],
        [check("backend"), check("frontend", app={"slug": "other"})],
        [check("backend"), check("frontend", sha=OLD)],
        [*GREEN["check_runs"], check("backend", conclusion="cancelled")],
    ],
)
def test_gate_refuses(runs: list[dict[str, Any]]) -> None:
    assert not deploy.ci_passed({"check_runs": runs}, NEW)


@pytest.mark.parametrize(
    "value",
    ['script-src "x"', "script-src {env.HOME}", "script-src \\", "default-src 'self'"],
)
def test_csp_refuses_config_injection(tmp_path: Path, value: str) -> None:
    (tmp_path / "_headers").write_text(f"/*\n  Content-Security-Policy: {value}\n")
    with pytest.raises(deploy.DeployError):
        deploy.read_csp(tmp_path / "_headers")


def test_csp_does_not_follow_links(tmp_path: Path) -> None:
    (tmp_path / "real").write_text(f"  Content-Security-Policy: {CSP}\n")
    assert deploy.read_csp(tmp_path / "real") == CSP
    (tmp_path / "_headers").symlink_to(tmp_path / "real")
    with pytest.raises(deploy.DeployError):
        deploy.read_csp(tmp_path / "_headers")


def test_site_key(tmp_path: Path) -> None:
    app_env = tmp_path / "app.env"
    assert deploy.read_site_key(app_env) == ""
    app_env.write_text("# TURNSTILE_SITE_KEY=comment\nTURNSTILE_SITE_KEY=0x4AAA_b-1 \n")
    assert deploy.read_site_key(app_env) == "0x4AAA_b-1"
    app_env.write_text('TURNSTILE_SITE_KEY="quoted"\n')
    with pytest.raises(deploy.DeployError):
        deploy.read_site_key(app_env)


def test_build_gets_the_site_key(tmp_path: Path) -> None:
    app_env = tmp_path / "app.env"
    app_env.write_text("TURNSTILE_SITE_KEY=public-key\n")
    seen: list[Mapping[str, str]] = []

    class Recorder(deploy.System):
        def _sandboxed(
            self,
            user: str,
            argv: Sequence[str],
            cwd: Path,
            env: Mapping[str, str],
            properties: Sequence[str],
        ) -> None:
            seen.append(env)

    Recorder(deploy.Paths(app_env=app_env)).build(tmp_path / "release", NEW)

    assert {env["VITE_TURNSTILE_SITE_KEY"] for env in seen} == {"public-key"}


class FakeSystem(deploy.System):
    def __init__(self, paths: deploy.Paths) -> None:
        super().__init__(paths)
        self.sha = NEW
        self.checks: Mapping[str, Any] = GREEN
        self.fail: str | None = None
        self.unhealthy: set[str] = set()
        self.built: list[str] = []
        self.link_static = False

    def main_sha(self) -> str:
        return self.sha

    def check_runs(self, sha: str) -> Mapping[str, Any]:
        return self.checks

    def _step(self, name: str) -> None:
        if self.fail == name:
            raise deploy.DeployError(name)

    def prepare(self, release: Path) -> None:
        release.mkdir()

    def build(self, release: Path, sha: str) -> None:
        self.built.append(sha)
        self._step("build")
        build = release / "frontend" / "build"
        build.mkdir(parents=True)
        (build / "_headers").write_text(f"/*\n  Content-Security-Policy: {CSP}\n")
        if self.link_static:
            (build / "leak").symlink_to("/etc")

    def seal(self, release: Path) -> None:
        pass

    def copy_db(self, target: Path) -> None:
        copy_database(self.paths.database, target)

    def migrate(self, release: Path) -> None:
        self._step("migrate")

    def restart(self) -> None:
        pass

    def healthy(self) -> bool:
        return Path(os.readlink(self.paths.current)).name not in self.unhealthy


@pytest.fixture
def system(tmp_path: Path) -> FakeSystem:
    paths = deploy.Paths(
        releases=tmp_path / "releases",
        current=tmp_path / "current",
        state=tmp_path / "state",
        database=tmp_path / "app.db",
        db_copies=tmp_path / "copies",
    )
    for directory in (paths.releases / OLD, paths.state, paths.db_copies):
        directory.mkdir(parents=True)
    with closing(sqlite3.connect(paths.database)) as con:
        con.execute("CREATE TABLE t (x)")
        con.execute("CREATE TABLE app_state (key TEXT PRIMARY KEY, value TEXT)")
    paths.current.symlink_to(paths.releases / OLD)
    (paths.state / "state.json").write_text(json.dumps({"current": OLD}))
    return FakeSystem(paths)


def deployer(system: FakeSystem) -> deploy.Deployer:
    return deploy.Deployer(system.paths, system)


def pointed(system: FakeSystem) -> str:
    return Path(os.readlink(system.paths.current)).name


def state(system: FakeSystem) -> dict[str, Any]:
    return json.loads((system.paths.state / "state.json").read_text())


def test_deploys_then_rolls_back_and_holds(system: FakeSystem) -> None:
    (system.paths.db_copies / "earlier.db").write_text("x")
    assert deployer(system).run() == f"deploy status=ok sha={NEW}"
    assert pointed(system) == NEW
    assert state(system) == {"current": NEW, "previous": OLD}
    headers = (system.paths.releases / NEW / "headers.caddy").read_text()
    assert f'Content-Security-Policy "{CSP}"' in headers
    # Only the copy made for this deploy stays, until the next one.
    [copy] = system.paths.db_copies.iterdir()
    assert copy.name.endswith(f"-{NEW}.db")

    assert deployer(system).rollback() == f"rollback status=ok sha={OLD}"
    assert pointed(system) == OLD
    assert "failed_before" in deployer(system).run()
    deployer(system).retry()
    assert deployer(system).run() == f"deploy status=ok sha={NEW}"


def test_waits_for_ci(system: FakeSystem) -> None:
    system.checks = {"check_runs": []}
    assert "waiting" in deployer(system).run()
    assert not system.built


@pytest.mark.parametrize("step", ["build", "migrate", "health", "static"])
def test_failure_keeps_previous_release(system: FakeSystem, step: str) -> None:
    system.fail = step
    system.unhealthy = {NEW} if step == "health" else set()
    system.link_static = step == "static"
    for _ in range(deploy.MAX_ATTEMPTS):
        with pytest.raises(deploy.DeployError):
            deployer(system).run()
        assert pointed(system) == OLD
        assert not (system.paths.releases / NEW).exists()
    assert "failed_before" in deployer(system).run()
    assert len(system.built) == deploy.MAX_ATTEMPTS


def test_recovers_from_a_run_that_died_after_switching(system: FakeSystem) -> None:
    (system.paths.releases / NEW).mkdir()
    deployer(system)._point(NEW)  # pyright: ignore[reportPrivateUsage]
    system.checks = {"check_runs": []}
    deployer(system).run()
    assert pointed(system) == OLD


def test_old_db_copies_are_deleted(system: FakeSystem) -> None:
    old = system.paths.db_copies / "old.db"
    old.write_text("x")
    past = time.time() - 30 * 86400
    os.utime(old, (past, past))
    system.sha = OLD
    deployer(system).run()
    assert not old.exists()


class FakeGoogle(urllib.request.OpenerDirector):
    def __init__(self) -> None:
        super().__init__()
        self.requests: list[urllib.request.Request] = []
        self.body = b""

    def open(self, fullurl: Any, data: Any = None, timeout: Any = None) -> Any:
        self.requests.append(fullurl)
        if fullurl.data is not None:
            self.body = fullurl.data.read()
            return io.BytesIO(b"{}")
        return io.BytesIO(b'{"access_token": "test-token"}')


def test_backup_uploads_a_usable_copy(system: FakeSystem, tmp_path: Path) -> None:
    google = FakeGoogle()
    work = tmp_path / "work"
    work.mkdir()
    name = backup.backup(system.paths.database, work, "test-bucket", google, 0)
    assert name == "app-19700101T000000Z.db.gz"
    token, upload = google.requests
    assert token.get_header("Metadata-flavor") == "Google"
    assert "ifGenerationMatch=0" in upload.full_url
    (tmp_path / "restored.db").write_bytes(gzip.decompress(google.body))
    with closing(sqlite3.connect(tmp_path / "restored.db")) as con:
        names = con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        assert names.fetchall() == [("t",), ("app_state",)]
    assert not list(work.iterdir())
    assert backed_up(system.paths.database) == [("last_backup_at", "0")]
    backup.backup(system.paths.database, work, "test-bucket", google, 60.5)
    assert backed_up(system.paths.database) == [("last_backup_at", "60")]


def backed_up(database: Path) -> list[tuple[str, str]]:
    with closing(sqlite3.connect(database)) as con:
        return con.execute("SELECT key, value FROM app_state").fetchall()


def test_failed_upload_records_no_time(system: FakeSystem, tmp_path: Path) -> None:
    class Refusing(FakeGoogle):
        def open(self, fullurl: Any, data: Any = None, timeout: Any = None) -> Any:
            if fullurl.data is not None:
                raise OSError("refused")
            return super().open(fullurl, data, timeout)

    with pytest.raises(OSError, match="refused"):
        backup.backup(system.paths.database, tmp_path, "test-bucket", Refusing(), 0)
    assert backed_up(system.paths.database) == []


def test_caddy_tells_browsers_to_use_only_https() -> None:
    caddyfile = (Path(__file__).parents[1] / "Caddyfile").read_text()
    found = re.findall(
        r"^(\t*)header Strict-Transport-Security (.+)$", caddyfile, re.MULTILINE
    )

    # Once, for the whole site (one tab), and for this host only.
    assert found == [("\t", '"max-age=604800"')]
