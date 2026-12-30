"""The Lab's box without Docker (#1390): the rules, the argument lists, the sweep and the helper's pieces. The tests that need a
real container are in test_lab_box_docker.py."""

from __future__ import annotations

import asyncio
import copy
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from mifal import lab_box, lab_box_helper
from mifal.lab_box import Box, BoxError, BoxLocked, Done, LockedResult

CID = "a" * 64
OTHER = "b" * 64
IMAGE_ENV = ["PATH=/usr/bin", "NODE_VERSION=22.1.0", "YARN_VERSION=1.22.22"]
HOSTILE = [
    "echo 'it''s' \"quoted\"", "echo a\necho b", "echo $(touch /tmp/pwned)", "echo `id`; touch pwned", "-rf /",
    "../../etc/passwd", "a; rm -rf ~", "x | y && z", "$(cat /etc/passwd)", "\x00\x01 weird", "--help", "' ; touch x #",
]


def good() -> dict[str, Any]:
    """What `docker inspect` gives for a box made by `create_args`, as far as the rules look."""
    env = [*IMAGE_ENV, "HOME=/tmp", *[f"{n}=" for n in lab_box.PROXY_NAMES]]
    return {
        "Config": {"User": "10001:10001", "Env": env, "Labels": {"mifal.lab": "1", "mifal.lab.experiment": "x"}},
        "HostConfig": {
            "Privileged": False, "NetworkMode": "none", "ReadonlyRootfs": True, "CapDrop": ["ALL"], "CapAdd": None,
            "SecurityOpt": ["no-new-privileges"], "NanoCpus": 4_000_000_000, "Memory": 4 * 1024**3, "MemorySwap": 4 * 1024**3,
            "PidsLimit": 512, "Binds": None, "Devices": None, "DeviceRequests": None, "PortBindings": {}, "ExtraHosts": None,
            "GroupAdd": None, "Links": None, "Sysctls": None, "VolumesFrom": None, "PidMode": "", "IpcMode": "private",
            "UTSMode": "", "UsernsMode": "", "CgroupnsMode": "private", "Tmpfs": {"/work": f"rw,exec,size={lab_box.WORK_BYTES},uid=1000", "/tmp": f"rw,exec,size={lab_box.TMP_BYTES}"},
        },
        "Mounts": [{"Type": "tmpfs", "Destination": "/work"}],
    }


def broken(mutate: Any) -> dict[str, Any]:
    record = copy.deepcopy(good())
    mutate(record)
    return record


def test_a_good_record_passes() -> None:
    assert lab_box.rule_breaks(good(), IMAGE_ENV) == []
    assert lab_box.rule_breaks([good()], IMAGE_ENV) == []


RULES = {
    "privileged": lambda r: r["HostConfig"].update(Privileged=True),
    "host network": lambda r: r["HostConfig"].update(NetworkMode="host"),
    "bridge network": lambda r: r["HostConfig"].update(NetworkMode="bridge"),
    "no network setting": lambda r: r["HostConfig"].pop("NetworkMode"),
    "folder mounted": lambda r: r["HostConfig"].update(Binds=["/Users/x:/host"]),
    "socket mounted": lambda r: r["HostConfig"].update(Binds=["/var/run/docker.sock:/var/run/docker.sock"]),
    "mount of a folder": lambda r: r["Mounts"].append({"Type": "bind", "Source": "/Users/x", "Destination": "/h"}),
    "mount with --mount": lambda r: r["HostConfig"].update(Mounts=[{"Type": "bind"}]),
    "root": lambda r: r["Config"].update(User=""),
    "other user": lambda r: r["Config"].update(User="0:0"),
    "capabilities kept": lambda r: r["HostConfig"].update(CapDrop=None),
    "capability added": lambda r: r["HostConfig"].update(CapAdd=["SYS_ADMIN"]),
    "new privileges": lambda r: r["HostConfig"].update(SecurityOpt=[]),
    "seccomp off": lambda r: r["HostConfig"].update(SecurityOpt=["no-new-privileges", "seccomp=unconfined"]),
    "too many cpus": lambda r: r["HostConfig"].update(NanoCpus=8_000_000_000),
    "no cpu limit": lambda r: r["HostConfig"].update(NanoCpus=0),
    "too much memory": lambda r: r["HostConfig"].update(Memory=8 * 1024**3),
    "no memory limit": lambda r: r["HostConfig"].update(Memory=0),
    "unlimited swap": lambda r: r["HostConfig"].update(MemorySwap=-1),
    "unlimited processes": lambda r: r["HostConfig"].update(PidsLimit=0),
    "too many processes": lambda r: r["HostConfig"].update(PidsLimit=100000),
    "writable root": lambda r: r["HostConfig"].update(ReadonlyRootfs=False),
    "device": lambda r: r["HostConfig"].update(Devices=[{"PathOnHost": "/dev/sda"}]),
    "port": lambda r: r["HostConfig"].update(PortBindings={"80/tcp": [{}]}),
    "extra host": lambda r: r["HostConfig"].update(ExtraHosts=["h:1.1.1.1"]),
    "group": lambda r: r["HostConfig"].update(GroupAdd=["docker"]),
    "host pid": lambda r: r["HostConfig"].update(PidMode="host"),
    "host ipc": lambda r: r["HostConfig"].update(IpcMode="host"),
    "other container's network": lambda r: r["HostConfig"].update(NetworkMode="container:abc"),
    "host user namespace": lambda r: r["HostConfig"].update(UsernsMode="host"),
    "other tmpfs": lambda r: r["HostConfig"].update(Tmpfs={"/etc": "rw"}),
    "login variable": lambda r: r["Config"]["Env"].append("CLAUDE_CODE_OAUTH_TOKEN=x"),
    "host variable": lambda r: r["Config"]["Env"].append("GITHUB_TOKEN=x"),
    "proxy": lambda r: r["Config"]["Env"].append("HTTP_PROXY=http://proxy:3128"),
    "work without a size": lambda r: r["HostConfig"]["Tmpfs"].update({"/work": "rw,exec"}),
    "work too small": lambda r: r["HostConfig"]["Tmpfs"].update({"/work": "rw,size=1g"}),
    "work too big": lambda r: r["HostConfig"]["Tmpfs"].update({"/work": f"rw,size={lab_box.WORK_BYTES * 2}"}),
    "tmp without a size": lambda r: r["HostConfig"]["Tmpfs"].update({"/tmp": "rw"}),
    "work missing": lambda r: r["HostConfig"]["Tmpfs"].pop("/work"),
    "no label": lambda r: r["Config"].update(Labels={}),
    "no host config": lambda r: r.pop("HostConfig"),
}


@pytest.mark.parametrize("rule", sorted(RULES))
def test_every_broken_rule_is_found(rule: str) -> None:
    assert lab_box.rule_breaks(broken(RULES[rule]), IMAGE_ENV), rule


def test_unreadable_records_are_broken() -> None:
    for record in (None, {}, [], "x", {"HostConfig": {}}):
        assert lab_box.rule_breaks(record, IMAGE_ENV), record


def test_a_kernel_without_a_process_limit_is_allowed() -> None:
    """The ticket asks for a limit on processes 'where Docker supports it': Docker leaves the field null then."""
    assert lab_box.rule_breaks(broken(lambda r: r["HostConfig"].update(PidsLimit=None)), IMAGE_ENV) == []


def test_the_sizes_of_the_memory_folders_are_read_in_every_form_docker_keeps() -> None:
    assert lab_box.tmpfs_size("rw,exec,size=2147483648,uid=1000") == 2 * 1024**3
    assert lab_box.tmpfs_size("rw,size=2g") == 2 * 1024**3 and lab_box.tmpfs_size("size=512m,mode=1777") == 512 * 1024**2
    assert lab_box.tmpfs_size("rw,size=") is None and lab_box.tmpfs_size("rw,size=big") is None and lab_box.tmpfs_size(None) is None


def test_the_box_has_room_for_a_repo_and_lives_four_hours() -> None:
    args = lab_box.create_args("x")
    assert f"/work:rw,exec,nosuid,nodev,size={lab_box.WORK_BYTES},uid=1000,gid=1000,mode=0755" in args
    assert f"/tmp:rw,exec,nosuid,nodev,size={lab_box.TMP_BYTES},mode=1777" in args
    assert args[args.index(lab_box.IMAGE) + 1:] == [str(4 * 3600), "cat"] and lab_box.SWEEP_MIN_AGE_S == 4 * 3600
    assert lab_box.WORK_BYTES - lab_box.WORK_RESERVE_BYTES >= 1024**3 + 400 * 1024**2  # a repo of 350 MB with its history fits
    assert lab_box.WORK_BYTES + lab_box.TMP_BYTES <= lab_box.MEMORY_BYTES


def test_create_args_hold_every_rule_and_nothing_of_the_host(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in {"ANTHROPIC_API_KEY": "sk-secret-1", "GH_TOKEN": "ghp_secret_2", "CLAUDE_CODE_OAUTH_TOKEN": "tok-3", "HOME": "/Users/someone"}.items():
        monkeypatch.setenv(name, value)
    args = lab_box.create_args("exp-1", host="h", pid=42)
    text = " ".join(args)
    for want in ("--network none", "--read-only", "--cap-drop ALL", "--security-opt no-new-privileges", "--cpus 4", "--memory 4g",
                 "--pids-limit 512", "--user 10001:10001", "--label mifal.lab=1", "--label mifal.lab.experiment=exp-1", "--pull never"):
        assert want in text, want
    assert lab_box.IMAGE in args and "@sha256:" in lab_box.IMAGE
    for forbidden in ("--privileged", "--network host", "--volume", "-v ", "--mount", "--device", "--pid host", "--env-file", "--publish", "-p "):
        assert forbidden not in text
    for secret in ("sk-secret-1", "ghp_secret_2", "tok-3", "/Users/someone"):
        assert secret not in text
    # the only variables: HOME=/tmp and the proxy names, empty
    assert sorted(a for i, a in enumerate(args) if args[i - 1] == "-e" and not a.endswith("=")) == ["HOME=/tmp"]


def test_the_docker_command_gets_a_short_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("ANTHROPIC_API_KEY", "GH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "AWS_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(name, "x")
    monkeypatch.setenv("DOCKER_HOST", "unix:///x.sock")
    env = lab_box.host_env()
    assert set(env) <= {*lab_box.HOST_ENV_KEYS, "DOCKER_HOST"} and env["DOCKER_HOST"] == "unix:///x.sock"
    assert "GH_TOKEN" not in env and "ANTHROPIC_API_KEY" not in env


# ---- the argument list of a call ----


class Recorder:
    """A stand-in for `run_docker`: records every call and answers with what the test says."""

    def __init__(self, answer: Any = None) -> None:
        self.calls: list[tuple[tuple[str, ...], bytes | None]] = []
        self.answer = answer or (lambda argv, stdin: Done(0, json.dumps({"ok": True, "output": "ok", "exit_code": 0}).encode()))

    async def __call__(self, *argv: str, stdin: bytes | None = None, limit_s: float = 30.0, max_bytes: int = 0, max_err: int = 0) -> Done:
        self.calls.append((argv, stdin))
        return self.answer(argv, stdin)


def checked_box() -> Box:
    box = Box(CID, "t")
    box.checked = True
    return box


def test_the_host_argument_list_is_the_same_for_every_hostile_input(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = Recorder()
    monkeypatch.setattr(lab_box, "run_docker", rec)
    box = checked_box()

    async def go() -> None:
        for text in HOSTILE:
            await box.call("run", {"command": text})
            await box.call("read", {"path": text})
            await box.call("write", {"path": text, "content": text})
            await box.call("edit", {"path": text, "old": text, "new": text})
            await box.call("search", {"pattern": text, "glob": text})

    asyncio.run(go())
    assert len(rec.calls) == 5 * len(HOSTILE)
    argvs = {argv for argv, _ in rec.calls}
    assert len(argvs) == 1  # one and the same list for all of it
    argv = next(iter(argvs))
    assert argv[:5] == ("exec", "-i", "--user", "1000:1000", CID)
    for _, stdin in rec.calls:
        assert stdin is not None and json.loads(stdin)["op"] in lab_box.TOOL_OPS
    # the text of the agent is in the JSON on stdin and nowhere in the argument list
    flat = " ".join(argv)
    for text in HOSTILE:
        assert text not in flat


def test_a_key_of_the_agent_cannot_change_the_operation(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = Recorder()
    monkeypatch.setattr(lab_box, "run_docker", rec)
    asyncio.run(checked_box().call("read", {"path": "a", "op": "run", "command": "touch x"}))
    assert json.loads(rec.calls[0][1] or b"")["op"] == "read"


def test_an_unchecked_or_removed_box_refuses_every_call(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = Recorder()
    monkeypatch.setattr(lab_box, "run_docker", rec)
    with pytest.raises(BoxError):
        asyncio.run(Box(CID, "t").call("run", {"command": "ls"}))
    with pytest.raises(BoxError):
        asyncio.run(checked_box().call("rm_rf", {}))
    assert rec.calls == []


def test_put_and_take_refuse_a_box_that_is_not_checked_or_is_removed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    rec = Recorder()
    monkeypatch.setattr(lab_box, "run_docker", rec)
    tar = tmp_path / "in.tar"
    tar.write_bytes(b"")
    with pytest.raises(BoxError):
        asyncio.run(Box(CID, "t").put(tar))
    with pytest.raises(BoxError):
        asyncio.run(Box(CID, "t").take())
    closed = checked_box()
    closed._closed = True
    with pytest.raises(BoxError):
        asyncio.run(closed.take())
    assert rec.calls == []
    assert "put" not in lab_box.TOOL_OPS and "take" not in lab_box.TOOL_OPS and "pack" not in lab_box.TOOL_OPS


def test_put_streams_one_tar_with_fixed_arguments(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    seen: list[tuple[str, ...]] = []

    async def fake(*argv: str, stdin: Any = None, limit_s: float = 30.0, max_bytes: int = 0, max_err: int = 0) -> Done:
        seen.append(argv)
        assert stdin.read() == b"tar-bytes"  # an open file, not bytes held in memory
        return Done(0)

    monkeypatch.setattr(lab_box, "run_docker", fake)
    tar = tmp_path / "in.tar"
    tar.write_bytes(b"tar-bytes")
    asyncio.run(checked_box().put(tar))
    assert seen == [("exec", "-i", "--user", "1000:1000", CID, "tar", "-x", "-f", "-", "-C", "/work", "--no-same-owner")]


def test_put_says_when_the_box_is_full_and_when_it_fails(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    answers = iter([Done(2, err=b"tar: x: Cannot write: No space left on device\n"), Done(1, err=b"boom\n")])
    monkeypatch.setattr(lab_box, "run_docker", Recorder(lambda argv, stdin: next(answers)))
    tar = tmp_path / "in.tar"
    tar.write_bytes(b"x")
    with pytest.raises(lab_box.NoSpace):
        asyncio.run(checked_box().put(tar))
    with pytest.raises(BoxError, match="boom"):
        asyncio.run(checked_box().put(tar))


def test_take_ends_every_process_before_it_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    def answer(argv: tuple[str, ...], stdin: bytes | None) -> Done:
        op = json.loads(stdin or b"{}")["op"]
        return Done(0, json.dumps({"ok": True, "ended_all": True}).encode()) if op == "stop" else Done(0, b"TAR", b'{"left_out": [], "more": 0}\n')

    rec = Recorder(answer)
    monkeypatch.setattr(lab_box, "run_docker", rec)
    done = asyncio.run(checked_box().take())
    assert done.out == b"TAR"
    assert [json.loads(c[1] or b"{}")["op"] for c in rec.calls] == ["stop", "pack"]


def test_a_snapshot_reads_the_results_and_ends_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = Recorder(lambda argv, stdin: Done(0, b"TAR", b'{"left_out": [], "more": 0}\n'))
    monkeypatch.setattr(lab_box, "run_docker", rec)
    done = asyncio.run(checked_box().take(end=False))  # #1464: an Explore's results every minute, while the agent works
    assert done.out == b"TAR"
    assert [json.loads(c[1] or b"{}")["op"] for c in rec.calls] == ["pack"]


def test_a_box_has_no_status_or_note_unless_an_explore_sets_them() -> None:
    box = checked_box()
    assert box.status is None and box.note is None


def test_take_refuses_when_a_process_cannot_be_ended(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = Recorder(lambda argv, stdin: Done(0, json.dumps({"ok": True, "ended_all": False}).encode()))
    monkeypatch.setattr(lab_box, "run_docker", rec)
    with pytest.raises(BoxError, match="still has running"):
        asyncio.run(checked_box().take())
    assert len(rec.calls) == 1


def test_a_call_that_gets_no_answer_ends_everything_and_then_removes_the_box(monkeypatch: pytest.MonkeyPatch) -> None:
    ops: list[str] = []

    def answer(argv: tuple[str, ...], stdin: bytes | None) -> Done:
        if argv[0] == "exec":
            op = json.loads(stdin or b"{}")["op"]
            ops.append(op)
            return Done(-1, timed_out=True)
        return Done(0, b"[]")

    monkeypatch.setattr(lab_box, "run_docker", Recorder(answer))
    box = checked_box()
    result = asyncio.run(box.call("run", {"command": "sleep 999"}))
    assert result["ok"] is False and "removed" in result["error"]
    assert ops == ["run", "stop"]  # the helper's `stop` was tried, it failed too: the box went
    assert box.checked is False


def test_a_call_is_logged_with_its_time(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lab_box, "run_docker", Recorder())
    box = checked_box()
    asyncio.run(box.call("run", {"command": "ls"}))
    assert box.log.calls[0]["tool"] == "run" and box.log.calls[0]["what"] == "ls" and box.log.calls[0]["seconds"] >= 0


def test_a_refused_call_counts_once_per_id() -> None:
    log = lab_box.BoxLog()
    log.refuse("Bash", "t1")
    log.refuse("Bash", "t1")
    log.refuse("Read", "t2")
    assert log.refused == ["Bash", "Read"]


# ---- the locked-box check ----


def test_the_check_needs_all_five_results() -> None:
    names = list(lab_box.CHECK_NAMES)
    assert len(names) == 5
    assert LockedResult({n: [] for n in names}).ok
    for name in names:
        assert not LockedResult({**{n: [] for n in names}, name: ["x"]}).ok  # something was reached
        assert not LockedResult({n: [] for n in names if n != name}).ok  # a missing result counts as failed
        assert not LockedResult({**{n: [] for n in names}, name: None}).ok  # so does an unreadable one
    assert not LockedResult({}).ok


def test_a_check_that_gets_no_answer_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lab_box, "run_docker", Recorder(lambda a, s: Done(1, b"")))
    assert not asyncio.run(lab_box.locked_check(CID, "/Users/x")).ok


# ---- finding and removing the Lab's containers ----


class Daemon:
    """A stand-in docker daemon with containers by id: labels, creation time, and what was removed."""

    def __init__(self, containers: dict[str, dict[str, Any]]) -> None:
        self.containers = containers
        self.removed: list[str] = []
        self.commands: list[tuple[str, ...]] = []

    def __call__(self, argv: tuple[str, ...], stdin: bytes | None) -> Done:
        self.commands.append(argv)
        if argv[0] == "ps":
            want = [a for a in argv if a.startswith("label=")]
            ids = [i for i, c in self.containers.items() if all(w.split("=", 1)[1] in [f"{k}={v}" for k, v in c["labels"].items()] for w in want)]
            return Done(0, "\n".join(ids).encode())
        if argv[0] == "inspect":
            c = self.containers.get(argv[1])
            if c is None:
                return Done(1)
            return Done(0, json.dumps([{"Config": {"Labels": c["labels"]}, "Created": c.get("created", "2020-01-01T00:00:00.1Z")}]).encode())
        if argv[0] == "rm":
            self.removed.append(argv[-1])
            self.containers.pop(argv[-1], None)
            return Done(0)
        return Done(1)


def lab_labels(pid: int, host: str | None = None, experiment: str = "x") -> dict[str, str]:
    return {"mifal.lab": "1", "mifal.lab.experiment": experiment, "mifal.lab.pid": str(pid), "mifal.lab.host": host or lab_box.socket.gethostname()}


def test_remove_never_touches_a_container_without_the_label(monkeypatch: pytest.MonkeyPatch) -> None:
    daemon = Daemon({CID: {"labels": {"mifal.lab": "1"}}, OTHER: {"labels": {"app": "db"}}})
    monkeypatch.setattr(lab_box, "run_docker", Recorder(daemon))
    assert asyncio.run(lab_box.remove(OTHER)) is False
    assert asyncio.run(lab_box.remove("not-an-id")) is False
    assert asyncio.run(lab_box.remove("-f")) is False
    assert daemon.removed == []
    assert asyncio.run(lab_box.remove(CID)) is True
    assert daemon.removed == [CID]


def test_sweep_removes_only_the_labelled_containers_of_a_dead_mifal(monkeypatch: pytest.MonkeyPatch) -> None:
    dead, alive, unlabelled, foreign = "1" * 64, "2" * 64, "3" * 64, "4" * 64
    daemon = Daemon({
        dead: {"labels": lab_labels(111)},
        alive: {"labels": lab_labels(222), "created": "2999-01-01T00:00:00Z"},  # young, its mifal is alive
        unlabelled: {"labels": {"app": "db"}},
        foreign: {"labels": {"mifal.lab": "0"}},
    })
    monkeypatch.setattr(lab_box, "run_docker", Recorder(daemon))
    removed = asyncio.run(lab_box.sweep(pid_alive=lambda pid: pid == 222))
    assert removed == [dead] and daemon.removed == [dead]
    assert unlabelled in daemon.containers and foreign in daemon.containers and alive in daemon.containers


def test_sweep_removes_an_old_box_even_when_the_pid_looks_alive(monkeypatch: pytest.MonkeyPatch) -> None:
    daemon = Daemon({CID: {"labels": lab_labels(222), "created": "2020-01-01T00:00:00Z"}})
    monkeypatch.setattr(lab_box, "run_docker", Recorder(daemon))
    assert asyncio.run(lab_box.sweep(pid_alive=lambda pid: True)) == [CID]


def _created(hours_ago: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_sweep_keeps_a_three_hour_box_of_a_live_mifal_and_removes_a_five_hour_one(monkeypatch: pytest.MonkeyPatch) -> None:
    young, old = "5" * 64, "6" * 64
    daemon = Daemon({young: {"labels": lab_labels(222), "created": _created(3)}, old: {"labels": lab_labels(222), "created": _created(5)}})
    monkeypatch.setattr(lab_box, "run_docker", Recorder(daemon))
    assert asyncio.run(lab_box.sweep(pid_alive=lambda pid: True)) == [old]
    assert young in daemon.containers


def test_sweep_leaves_a_young_box_of_another_host(monkeypatch: pytest.MonkeyPatch) -> None:
    daemon = Daemon({CID: {"labels": lab_labels(1, host="elsewhere"), "created": "2999-01-01T00:00:00Z"}})
    monkeypatch.setattr(lab_box, "run_docker", Recorder(daemon))
    assert asyncio.run(lab_box.sweep(pid_alive=lambda pid: False)) == []


def test_the_experiment_filter_is_part_of_the_listing(monkeypatch: pytest.MonkeyPatch) -> None:
    daemon = Daemon({CID: {"labels": lab_labels(1, experiment="mine")}, OTHER: {"labels": lab_labels(1, experiment="theirs")}})
    monkeypatch.setattr(lab_box, "run_docker", Recorder(daemon))
    assert asyncio.run(lab_box.lab_ids("mine")) == [CID]
    assert asyncio.run(lab_box.lab_ids()) == [CID, OTHER]


# ---- Docker missing or not running ----


def test_docker_missing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    assert asyncio.run(lab_box.status())[0] == "missing"
    with pytest.raises(lab_box.DockerMissing) as e:
        asyncio.run(lab_box.require_docker())
    assert e.value.what == "Docker is not installed" and "install Docker" in e.value.next


def test_docker_not_running(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake = tmp_path / "docker"
    fake.write_text("#!/bin/sh\necho 'Cannot connect to the Docker daemon' >&2\nexit 1\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    state, detail = asyncio.run(lab_box.status())
    assert state == "not_running" and "Cannot connect" in detail
    with pytest.raises(lab_box.DockerNotRunning) as e:
        asyncio.run(lab_box.require_docker())
    assert e.value.what == "Docker is not running" and e.value.next == "start Docker, then mifal lab try-box --check-only"


def test_docker_running(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake = tmp_path / "docker"
    fake.write_text("#!/bin/sh\necho 27.1.2\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert asyncio.run(lab_box.status()) == ("ok", "Docker 27.1.2")


def test_a_docker_command_that_does_not_end_is_killed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake = tmp_path / "docker"
    fake.write_text("#!/bin/sh\nexec sleep 60\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    done = asyncio.run(lab_box.run_docker("version", limit_s=0.5))
    assert done.timed_out


def test_the_docker_command_never_sees_a_login(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake = tmp_path / "docker"
    fake.write_text("#!/bin/sh\nenv\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-login-1")
    monkeypatch.setenv("GH_TOKEN", "ghp-login-2")
    done = asyncio.run(lab_box.run_docker("x"))
    names = {line.split("=", 1)[0] for line in done.out.decode().splitlines()}
    assert "ANTHROPIC_API_KEY" not in names and "GH_TOKEN" not in names


# ---- the helper, run on the host in a stand-in /work (nothing that ends processes) ----


@pytest.fixture
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "work"
    root.mkdir()
    monkeypatch.setattr(lab_box_helper, "WORK", str(root))
    return root


def test_helper_paths_start_in_work(work: Path) -> None:
    assert lab_box_helper.resolve("a/b.txt") == str(work / "a" / "b.txt")
    assert lab_box_helper.resolve("/etc/hosts") == "/etc/hosts"  # absolute: the box's own /etc
    for bad in ("", None, "a\x00b", 5):
        with pytest.raises(ValueError):
            lab_box_helper.resolve(bad)


def test_helper_files(work: Path) -> None:
    assert lab_box_helper.op_write({"path": "dir/f.txt", "content": "héllo\nworld\n"})["output"].startswith("wrote 13 bytes")
    assert lab_box_helper.op_read({"path": "dir/f.txt"})["output"] == "héllo\nworld\n"
    assert lab_box_helper.op_read({"path": "dir/f.txt", "offset": 1, "limit": 1})["output"] == "world\n"
    assert "1 time" in lab_box_helper.op_edit({"path": "dir/f.txt", "old": "world", "new": "there"})["output"]
    assert (work / "dir" / "f.txt").read_text() == "héllo\nthere\n"
    (work / "dup.txt").write_text("a a")
    with pytest.raises(ValueError, match="2 times"):
        lab_box_helper.op_edit({"path": "dup.txt", "old": "a", "new": "b"})
    assert "2 times" in lab_box_helper.op_edit({"path": "dup.txt", "old": "a", "new": "b", "all": True})["output"]
    with pytest.raises(ValueError, match="not in"):
        lab_box_helper.op_edit({"path": "dup.txt", "old": "zzz", "new": "b"})


def test_helper_reads_regular_files_only(work: Path) -> None:
    os.mkfifo(work / "pipe")
    with pytest.raises(ValueError, match="not a regular file"):
        lab_box_helper.op_read({"path": "pipe"})
    with pytest.raises(ValueError, match="not a regular file"):
        lab_box_helper.op_read({"path": "/dev/null"})


def test_edit_in_a_crlf_file_changes_only_the_lines_asked_for(work: Path) -> None:
    path = work / "win.txt"
    path.write_bytes(b"one\r\ntwo\r\nthree\r\nfour\r\n")
    lab_box_helper.op_edit({"path": "win.txt", "old": "two", "new": "2"})
    assert path.read_bytes() == b"one\r\n2\r\nthree\r\nfour\r\n"
    # the agent writes LF; the file has CRLF: the match works and the new lines get the file's endings
    lab_box_helper.op_edit({"path": "win.txt", "old": "2\nthree", "new": "two\nand a half\nthree"})
    assert path.read_bytes() == b"one\r\ntwo\r\nand a half\r\nthree\r\nfour\r\n"
    lab_box_helper.op_edit({"path": "win.txt", "old": "four", "new": "4\nfive"})  # one line becomes two
    assert path.read_bytes() == b"one\r\ntwo\r\nand a half\r\nthree\r\n4\r\nfive\r\n"


def test_edit_keeps_every_other_byte_of_a_file_with_mixed_endings(work: Path) -> None:
    path = work / "mixed.txt"
    path.write_bytes(b"a\nb\r\nc\rd\n\xc3\xa9\r\n")
    lab_box_helper.op_edit({"path": "mixed.txt", "old": "c", "new": "C"})
    assert path.read_bytes() == b"a\nb\r\nC\rd\n\xc3\xa9\r\n"
    lab_box_helper.op_edit({"path": "mixed.txt", "old": "a\nb", "new": "a\nB"})  # found as written: nothing is converted
    assert path.read_bytes() == b"a\nB\r\nC\rd\n\xc3\xa9\r\n"


def test_edit_in_an_lf_file_stays_lf(work: Path) -> None:
    path = work / "unix.txt"
    path.write_bytes(b"a\nb\n")
    lab_box_helper.op_edit({"path": "unix.txt", "old": "a\nb", "new": "x\ny\nz"})
    assert path.read_bytes() == b"x\ny\nz\n"


@pytest.mark.timeout(10)  # the old code opened a pipe for reading and waited for a writer
def test_edit_refuses_a_pipe_and_a_file_that_is_not_a_regular_one(work: Path) -> None:
    os.mkfifo(work / "pipe")
    with pytest.raises(ValueError, match="not a regular file"):
        lab_box_helper.op_edit({"path": "pipe", "old": "a", "new": "b"})
    with pytest.raises(ValueError, match="not a regular file"):
        lab_box_helper.op_edit({"path": "/dev/null", "old": "a", "new": "b"})


def test_edit_refuses_a_file_over_the_size_limit_and_leaves_it_alone(work: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lab_box_helper, "FILE_BYTES", 100)
    path = work / "big.txt"
    path.write_bytes(b"needle " + b"x" * 200)
    with pytest.raises(ValueError, match="over 100 bytes"):
        lab_box_helper.op_edit({"path": "big.txt", "old": "needle", "new": "pin"})
    assert path.read_bytes() == b"needle " + b"x" * 200


def test_edit_refuses_a_file_that_is_not_utf8_text_and_leaves_it_alone(work: Path) -> None:
    path = work / "bin.dat"
    path.write_bytes(b"abc\xff\xfe")
    with pytest.raises(ValueError, match="not UTF-8"):
        lab_box_helper.op_edit({"path": "bin.dat", "old": "abc", "new": "x"})
    assert path.read_bytes() == b"abc\xff\xfe"


def test_helper_search(work: Path) -> None:
    (work / "a.py").write_text("x = 1\nneedle = 2\n")
    (work / "b.txt").write_text("needle\n")
    (work / "bin").write_bytes(b"needle\x00")
    out = lab_box_helper.op_search({"pattern": "needle"})["output"]
    assert f"{work}/a.py:2:needle = 2" in out and f"{work}/b.txt:1:needle" in out and f"{work}/bin:" not in out
    assert f"{work}/b.txt:" not in lab_box_helper.op_search({"pattern": "needle", "glob": "*.py"})["output"]
    assert lab_box_helper.op_search({"pattern": "nothing-here"})["output"] == "no match"
    with pytest.raises(ValueError, match="regular expression"):
        lab_box_helper.op_search({"pattern": "("})


def test_helper_search_in_one_file_and_in_a_path_that_is_not_there(work: Path) -> None:
    (work / "sum.py").write_text("x = 1\nneedle = 2\n")
    (work / "other.py").write_text("needle\n")
    out = lab_box_helper.op_search({"pattern": "needle", "path": str(work / "sum.py")})["output"]
    assert out == f"{work}/sum.py:2:needle = 2"  # a file named as the path is searched, and only it
    assert lab_box_helper.op_search({"pattern": "needle", "path": "sum.py"})["output"] == out  # relative to /work
    assert lab_box_helper.op_search({"pattern": "needle", "path": str(work / "sum.py"), "glob": "*.txt"})["output"] == "no match"
    with pytest.raises(ValueError, match="does not exist"):  # not "no match": the text may well be there
        lab_box_helper.op_search({"pattern": "needle", "path": str(work / "missing.py")})


def test_helper_cuts_long_output() -> None:
    long = "x" * 100000
    out = lab_box_helper.cut(long)
    assert len(out) < 30100 and "cut" in out and out.startswith("x") and out.endswith("x")
    assert lab_box_helper.cut("short") == "short"


def test_helper_run(work: Path) -> None:
    out = lab_box_helper.op_run({"command": "echo hello; echo oops >&2; exit 3"})
    assert out["exit_code"] == 3 and "hello" in out["output"] and "oops" in out["output"] and out["timed_out"] is False
    out = lab_box_helper.op_run({"command": "pwd"})
    assert Path(out["output"].strip()).resolve() == work.resolve()
    big = lab_box_helper.op_run({"command": "head -c 300000 /dev/zero | tr '\\0' y"})
    assert big["exit_code"] == 0 and len(big["output"]) < 30200 and "cut" in big["output"]


def test_helper_run_does_not_wait_for_a_background_child_that_holds_the_pipe(work: Path) -> None:
    pidfile = work / "bg.pid"
    out = lab_box_helper.op_run({"command": f"(sleep 30 & echo $! > {pidfile}); echo done", "timeout": 20})
    try:
        assert out["timed_out"] is False and "done" in out["output"] and out["exit_code"] == 0
    finally:
        os.kill(int(pidfile.read_text()), 9)


def test_helper_run_passes_its_time_limit(work: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The kill of everything is `end_all` (only inside a box: it ends every process of the user); here a stand-in ends the one."""
    pidfile = work / "pid"

    def end_one() -> bool:
        os.kill(int(pidfile.read_text()), 9)
        return True

    monkeypatch.setattr(lab_box_helper, "end_all", end_one)
    out = lab_box_helper.op_run({"command": f"echo $$ > {pidfile}; echo started; exec sleep 60", "timeout": 1.5})
    assert out["timed_out"] is True and out["ended_all"] is True and "started" in out["output"]
    assert "time limit" in out["output"] and out["exit_code"] == -9


def test_helper_refuses_to_end_everything_outside_a_box(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lab_box_helper, "in_box", lambda: False)
    killed: list[Any] = []
    monkeypatch.setattr(os, "kill", lambda *a: killed.append(a))
    with pytest.raises(RuntimeError, match="not inside a box"):
        lab_box_helper.end_all()
    assert killed == []


def test_the_helper_runs_as_the_box_runs_it() -> None:
    """The same arguments as `exec_args` (without Docker): a request on stdin, one JSON answer on stdout."""
    argv = lab_box.exec_args(CID)
    assert argv[-4:-1] == ["/usr/bin/python3", "-I", "-c"] and argv[-1] == lab_box.helper_source()
    for request, ok in (({"op": "nope"}, False), ({"op": "read", "path": 5}, False), ({"op": "write", "path": "x", "content": 5}, False)):
        done = subprocess.run([sys.executable, "-I", "-c", argv[-1]], input=json.dumps(request), capture_output=True, text=True, timeout=60, check=False)
        answer = json.loads(done.stdout.splitlines()[-1])
        assert answer["ok"] is ok and answer["error"]
    bad = subprocess.run([sys.executable, "-I", "-c", argv[-1]], input="not json", capture_output=True, text=True, timeout=60, check=False)
    assert json.loads(bad.stdout)["ok"] is False


def test_the_helper_checks_name_what_a_box_must_not_reach() -> None:
    names = [n for n, _ in lab_box_helper.CHECKS]
    assert names == list(lab_box.CHECK_NAMES)
    assert lab_box_helper.LOGIN_ENV.search("ANTHROPIC_API_KEY") and lab_box_helper.LOGIN_ENV.search("CLAUDE_CODE_OAUTH_TOKEN")
    assert lab_box_helper.LOGIN_ENV.search("GH_TOKEN") and not lab_box_helper.LOGIN_ENV.search("NODE_VERSION")


def test_an_odd_mount_is_found(monkeypatch: pytest.MonkeyPatch) -> None:
    mounts = [("/", "overlay"), ("/proc", "proc"), ("/dev", "tmpfs"), ("/work", "tmpfs"), ("/tmp", "tmpfs"), ("/etc/hosts", "ext4"), ("/usr/sbin/docker-init", "ext4"), ("/proc/kcore", "tmpfs")]
    monkeypatch.setattr(lab_box_helper, "mounts", lambda: mounts)
    assert lab_box_helper.odd_mounts() == []
    monkeypatch.setattr(lab_box_helper, "mounts", lambda: [*mounts, ("/host", "virtiofs")])
    assert lab_box_helper.odd_mounts() == ["/host (virtiofs)"]
    monkeypatch.setattr(lab_box_helper, "mounts", lambda: [*mounts, ("/dev/shm/x", "virtiofs")])
    assert lab_box_helper.odd_mounts() == ["/dev/shm/x (virtiofs)"]
    monkeypatch.setattr(lab_box_helper, "mounts", lambda: [("/", "overlay"), ("/work", "ext4")])
    assert lab_box_helper.odd_mounts() == ["/work (ext4)"]


def test_box_open_removes_a_box_that_breaks_a_rule_before_anything_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[str] = []

    async def fake(*argv: str, stdin: bytes | None = None, limit_s: float = 30.0, max_bytes: int = 0, max_err: int = 0) -> Done:
        ran.append(argv[0])
        if argv[:2] == ("image", "inspect"):
            return Done(0, json.dumps(IMAGE_ENV).encode())
        if argv[0] == "create":
            return Done(0, CID.encode())
        if argv[0] == "inspect":
            return Done(0, json.dumps([broken(RULES["bridge network"])]).encode())
        return Done(0, b"")

    async def ok() -> str:
        return "Docker 1"

    monkeypatch.setattr(lab_box, "run_docker", fake)
    monkeypatch.setattr(lab_box, "require_docker", ok)

    async def go() -> None:
        async with Box.open("t"):
            raise AssertionError("a box that breaks a rule must not be handed out")

    with pytest.raises(BoxLocked, match="network is on"):
        asyncio.run(go())
    assert "start" not in ran and "exec" not in ran  # nothing ran in it
    assert "rm" in ran  # and the box was removed


def test_box_open_removes_a_container_made_while_the_create_was_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    """A stop during `docker create` ends only the client; the daemon may still make the container, so it is looked for."""
    ran: list[tuple[str, ...]] = []
    labels = {"mifal.lab": "1", "mifal.lab.host": lab_box.socket.gethostname(), "mifal.lab.pid": str(os.getpid())}

    async def fake(*argv: str, stdin: bytes | None = None, limit_s: float = 30.0, max_bytes: int = 0, max_err: int = 0) -> Done:
        ran.append(argv)
        if argv[0] == "create":
            raise asyncio.CancelledError
        if argv[0] == "ps":
            return Done(0, f"{CID}\n{OTHER}\n".encode())
        if argv[0] == "inspect":
            mine = argv[1] == CID  # OTHER is a box of another process of the same experiment
            return Done(0, json.dumps([{"Config": {"Labels": labels if mine else {**labels, "mifal.lab.pid": "1"}}}]).encode())
        return Done(0, b"")

    async def ok() -> str:
        return "Docker 1"

    async def image(_say: Any) -> None:
        return None

    async def nothing() -> list[str]:
        return []

    monkeypatch.setattr(lab_box, "run_docker", fake)
    monkeypatch.setattr(lab_box, "require_docker", ok)
    monkeypatch.setattr(lab_box, "ensure_image", image)
    monkeypatch.setattr(lab_box, "sweep", nothing)

    async def go() -> None:
        async with Box.open("t"):
            raise AssertionError("no box was made")

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(go())
    assert ("rm", "-f", CID) in ran and ("rm", "-f", OTHER) not in ran


# ---- the doctor row: information only ----


def test_the_docker_row_is_always_ok_and_says_what_is_missing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from mifal import doctor

    monkeypatch.setenv("PATH", str(tmp_path))
    missing = doctor._check_docker()
    assert missing.id == "docker" and missing.status == "ok" and missing.fix is None
    assert "not installed" in missing.detail and "Only the Lab's box needs it" in missing.detail
    fake = tmp_path / "docker"
    fake.write_text("#!/bin/sh\nexit 1\n")
    fake.chmod(0o755)
    down = doctor._check_docker()
    assert down.status == "ok" and "not running" in down.detail and lab_box.NEXT_START in down.detail
    fake.write_text("#!/bin/sh\necho 27.1.2\n")
    up = doctor._check_docker()
    assert up.status == "ok" and "27.1.2" in up.detail and up.docs.endswith("#docker")
