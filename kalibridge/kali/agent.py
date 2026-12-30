"""KaliBridge's hands inside the Kali container.

The MCP server runs this script through `docker exec`, writes one request to its stdin
(`<byte length>\\n<json>`) and reads one JSON reply from its stdout. Running every operation
here, as root in the container, means the server never touches the filesystem itself and
errors come back as real Python exceptions instead of scraped command output.

It runs under Kali's own python (`/usr/bin/python3 -I`) with only psutil and PyYAML from
apt, so nothing an agent does to the persistent Python environment can break it.
"""

import base64
import csv
import datetime
import fnmatch
import grp
import hashlib
import io
import itertools
import json
import os
import platform
import pwd
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile

RUN_DIR = "/run/kalibridge"
VIRTUAL_FILESYSTEMS = ("/proc", "/sys", "/dev")


class OpError(Exception):
    """A failure whose message is written for the calling AI."""


# --- command execution -------------------------------------------------------------------


def _clip(path, limit):
    """Read a captured stream, keeping its head and tail when it is longer than limit."""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        if size <= limit:
            return f.read().decode("utf-8", "replace"), False
        head = f.read(limit // 2).decode("utf-8", "replace")
        f.seek(size - limit // 2)
        tail = f.read().decode("utf-8", "replace")
    return f"{head}\n\n[... {size - limit} bytes omitted ...]\n\n{tail}", True


def _kill_group(pgid):
    for sig, grace in ((signal.SIGTERM, 3), (signal.SIGKILL, 1)):
        try:
            os.killpg(pgid, sig)
        except ProcessLookupError:
            return
        deadline = time.monotonic() + grace
        while time.monotonic() < deadline:
            try:
                os.waitpid(-pgid, os.WNOHANG)
                os.killpg(pgid, 0)
            except (ProcessLookupError, ChildProcessError):
                return
            time.sleep(0.05)


def op_exec(argv, script, cwd, env, stdin, timeout, max_output):
    """Run one process to completion. Output goes through files, not pipes, so a command
    that leaves a background process behind still returns as soon as it exits itself.
    A script is handed over as a file too: the kernel caps a single argument at 128 KiB."""
    out_dir = "/tmp/kalibridge-output"
    os.makedirs(out_dir, exist_ok=True)
    # Commands run at the same time can read the same clock value; their process ids differ.
    stamp = f"{datetime.datetime.now():%Y%m%d-%H%M%S-%f}-{os.getpid()}"
    out_path, err_path = (f"{out_dir}/{stamp}.{name}" for name in ("stdout", "stderr"))
    script_path = f"{out_dir}/{stamp}.script"
    if script is not None:
        with open(script_path, "w") as f:
            f.write(script)
        argv = [*argv, script_path]
    started = time.monotonic()
    with open(out_path, "wb") as out, open(err_path, "wb") as err, tempfile.TemporaryFile() as inp:
        inp.write((stdin or "").encode())
        inp.seek(0)
        if not os.path.isdir(cwd):
            raise OpError(f"Working directory does not exist: {cwd}")
        try:
            process = subprocess.Popen(
                argv, cwd=cwd, env={**os.environ, **(env or {})},
                stdin=inp, stdout=out, stderr=err, start_new_session=True,
            )
        except FileNotFoundError:
            raise OpError(f"Program not found: {argv[0]}")
    try:
        process.wait(timeout)
        timed_out = False
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_group(process.pid)
    if script is not None:
        os.unlink(script_path)
    result = {
        "exit_code": None if timed_out else process.returncode,
        "timed_out": timed_out,
        "duration_seconds": round(time.monotonic() - started, 3),
        "full_output_files": [],
    }
    for name, path in (("stdout", out_path), ("stderr", err_path)):
        result[name], clipped = _clip(path, max_output)
        if clipped:
            result["full_output_files"].append(path)
        else:
            os.unlink(path)
    return result


# --- terminal sessions -------------------------------------------------------------------


def op_session_command(session_id, shell_pid, command_id, command):
    """Store a command for the session's shell to source (see shell.sh)."""
    if _foreground_group(shell_pid) != os.getpgid(shell_pid):
        # Someone started a program from the dashboard; typing now would feed it the command.
        raise OpError("A program that was started by hand is in the foreground of this session. "
                      "Use terminal_send_input to talk to it, or another session.")
    directory = f"{RUN_DIR}/{session_id}"
    os.makedirs(directory, exist_ok=True)
    path = f"{directory}/{command_id}.sh"
    with open(path, "w") as f:
        f.write(command)
    return {"path": path}


def op_session_stderr(session_id, command_id, max_output):
    path = f"{RUN_DIR}/{session_id}/{command_id}.err"
    if not os.path.exists(path):
        return {"stderr": ""}
    text, clipped = _clip(path, max_output)
    return {"stderr": text, "truncated": clipped}


def _session_members(shell_pid):
    """Every live process in the terminal session led by shell_pid."""
    import psutil

    members = []
    for p in psutil.process_iter():
        try:
            if os.getsid(p.pid) == shell_pid and p.status() != psutil.STATUS_ZOMBIE:
                members.append(p)
        except (ProcessLookupError, psutil.Error):
            pass
    return members


def _foreground_group(shell_pid):
    with open(f"/proc/{shell_pid}/stat") as f:
        return int(f.read().rpartition(")")[2].split()[5])


def op_session_processes(shell_pid):
    if not os.path.exists(f"/proc/{shell_pid}"):
        return {"processes": []}
    foreground = _foreground_group(shell_pid)
    found = []
    for p in _session_members(shell_pid):
        if p.pid == shell_pid:
            continue
        try:
            found.append({
                "pid": p.pid, "command": " ".join(p.cmdline()) or p.name(),
                "status": p.status(), "foreground": os.getpgid(p.pid) == foreground,
            })
        except Exception:
            continue  # exited while we were looking
    return {"processes": found}


def op_session_stop_command(shell_pid):
    """Stop whatever runs in the foreground: ask politely, then insist."""
    for sig, grace in ((signal.SIGINT, 2), (signal.SIGTERM, 2), (signal.SIGKILL, 2)):
        group = _foreground_group(shell_pid)
        if group == os.getpgid(shell_pid):
            # A builtin or sourced loop runs in the shell itself; only SIGINT is safe there.
            os.killpg(group, signal.SIGINT)
            return {"signal": "SIGINT"}
        os.killpg(group, sig)
        deadline = time.monotonic() + grace
        while time.monotonic() < deadline:
            time.sleep(0.05)
            if _foreground_group(shell_pid) != group:
                return {"signal": sig.name}
    return {"signal": "SIGKILL"}


def op_session_kill(shell_pid, session_id):
    """End a session: hang up its processes, then kill the ones that ignore that."""
    import psutil

    members = _session_members(shell_pid)
    for p in members:
        try:
            p.send_signal(signal.SIGHUP)
            p.send_signal(signal.SIGCONT)
        except psutil.Error:
            pass
    _, alive = psutil.wait_procs(members, timeout=2)
    for p in alive:
        try:
            p.kill()
        except psutil.Error:
            pass
    shutil.rmtree(f"{RUN_DIR}/{session_id}", ignore_errors=True)
    return {"killed": len(members)}


def op_session_reap():
    """Close shells left behind by a previous server process. Only the shells: jobs the
    agent detached with nohup or setsid carry on, as they would after a logout."""
    import psutil

    reaped = 0
    for p in psutil.process_iter():
        try:
            # How session_manager.py starts them; shells inside tmux and the like do not match.
            if "/opt/kalibridge/shell.sh" in p.cmdline() or p.environ().get("ZDOTDIR") == "/opt/kalibridge/zsh":
                p.send_signal(signal.SIGHUP)
                reaped += 1
        except (psutil.Error, ProcessLookupError):
            pass
    return {"reaped": reaped}


# --- filesystem --------------------------------------------------------------------------


def _iso(timestamp):
    return datetime.datetime.fromtimestamp(timestamp).astimezone().isoformat(timespec="seconds")


def _entry(path):
    st = os.lstat(path)
    kind = ("symlink" if stat.S_ISLNK(st.st_mode) else "directory" if stat.S_ISDIR(st.st_mode)
            else "file" if stat.S_ISREG(st.st_mode) else "special")
    entry = {"path": path, "type": kind, "size": st.st_size,
             "mode": stat.filemode(st.st_mode), "modified": _iso(st.st_mtime)}
    if kind == "symlink":
        entry["target"] = os.readlink(path)
    return entry


def _name(lookup, number):
    try:
        return lookup(number)[0]
    except KeyError:
        return str(number)


def _walk(path):
    for directory, names, files in os.walk(path):
        names[:] = sorted(n for n in names if os.path.join(directory, n) not in VIRTUAL_FILESYSTEMS)
        for name in itertools.chain(names, sorted(files)):
            yield os.path.join(directory, name)


def op_list(path, recursive, pattern, show_hidden, limit):
    if not os.path.isdir(path):
        raise OpError(f"Not a directory: {path}")
    paths = _walk(path) if recursive else (os.path.join(path, n) for n in sorted(os.listdir(path)))
    entries, truncated = [], False
    for p in paths:
        relative = os.path.relpath(p, path)
        if not show_hidden and any(part.startswith(".") for part in relative.split(os.sep)):
            continue
        if pattern and not fnmatch.fnmatch(os.path.basename(p), pattern):
            continue
        if len(entries) == limit:
            truncated = True
            break
        try:
            entries.append(_entry(p))
        except FileNotFoundError:
            pass
    return {"path": path, "entries": entries, "count": len(entries), "truncated": truncated}


def op_read(path, format, offset, limit):
    size = os.path.getsize(path)
    result = {"path": path, "size": size, "format": format}
    if format == "base64":
        with open(path, "rb") as f:
            f.seek(offset)
            chunk = f.read(limit or 1_000_000)
        end = offset + len(chunk)
        return {**result, "content": base64.b64encode(chunk).decode(),
                "next_offset": end if end < size else None}
    if format in ("json", "yaml"):
        with open(path, encoding="utf-8") as f:
            if format == "json":
                return {**result, "data": json.load(f)}
            import yaml
            # Round-trip through JSON turns dates and the like into strings.
            return {**result, "data": json.loads(json.dumps(yaml.safe_load(f), default=str))}

    limit = limit or 2000
    if format == "csv":
        with open(path, encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            rows = list(itertools.islice(reader, offset, offset + limit + 1))
        more = len(rows) > limit
        return {**result, "columns": reader.fieldnames or [], "data": rows[:limit],
                "next_offset": offset + limit if more else None}

    with open(path, "rb") as f:
        if b"\0" in f.read(8192):
            raise OpError(f"{path} looks binary. Read it with format='base64', or inspect it "
                          "with a command such as `file` or `xxd`.")
    lines, used, more = [], 0, False
    with open(path, encoding="utf-8", errors="replace", newline="") as f:
        for line in itertools.islice(f, offset, None):
            if len(lines) == limit or (lines and used + len(line) > 200_000):
                more = True
                break
            lines.append(line)
            used += len(line)
    return {**result, "content": "".join(lines), "lines": len(lines),
            "next_offset": offset + len(lines) if more else None}


def _serialise(data, format):
    if format == "json":
        return json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    if format == "yaml":
        import yaml
        return yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
    if not isinstance(data, list) or not all(isinstance(row, dict) for row in data):
        raise OpError("CSV data must be a list of objects, one per row.")
    columns = list(dict.fromkeys(key for row in data for key in row))
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, columns, lineterminator="\n")
    writer.writeheader()
    writer.writerows(data)
    return buffer.getvalue()


def op_write(path, content, data, format, mode, permissions):
    if (content is None) == (data is None):
        raise OpError("Give either content or data, not both and not neither.")
    if data is not None:
        if format not in ("json", "yaml", "csv"):
            raise OpError("Writing data needs format='json', 'yaml' or 'csv'.")
        payload = _serialise(data, format).encode()
    elif format == "base64":
        payload = base64.b64decode(content, validate=True)
    else:
        payload = content.encode()
    os.makedirs(os.path.dirname(path) or "/", exist_ok=True)
    existed = os.path.exists(path)
    with open(path, {"overwrite": "wb", "append": "ab", "create": "xb"}[mode]) as f:
        f.write(payload)
    if permissions:
        os.chmod(path, int(permissions, 8))
    return {"path": path, "bytes_written": len(payload), "created": not existed,
            "size": os.path.getsize(path)}


def op_edit(path, old_text, new_text, replace_all):
    with open(path, encoding="utf-8", newline="") as f:
        text = f.read()
    count = text.count(old_text) if old_text else 0
    if not old_text:
        raise OpError("old_text must not be empty.")
    if count == 0:
        raise OpError(f"old_text was not found in {path}. It must match exactly, including whitespace.")
    if count > 1 and not replace_all:
        raise OpError(f"old_text occurs {count} times in {path}. Include more surrounding text "
                      "to make it unique, or set replace_all=true.")
    first_line = text[:text.index(old_text)].count("\n") + 1
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text.replace(old_text, new_text))
    return {"path": path, "replacements": count, "first_line": first_line}


def op_delete(path, recursive):
    if os.path.realpath(path) == "/":
        raise OpError("Refusing to delete the root of the filesystem.")
    kind = _entry(path)["type"]
    if kind != "directory":
        os.unlink(path)
    elif recursive:
        shutil.rmtree(path)
    else:
        try:
            os.rmdir(path)
        except OSError:
            raise OpError(f"{path} is not empty. Set recursive=true to delete it with its contents.")
    return {"path": path, "deleted": kind}


def _destination(source, destination, overwrite):
    """Resolve where source ends up, with cp/mv's rule for existing directories."""
    os.lstat(source)
    if os.path.isdir(destination):
        destination = os.path.join(destination, os.path.basename(source.rstrip("/")))
    if os.path.lexists(destination):
        if os.path.realpath(source) == os.path.realpath(destination):
            raise OpError("Source and destination are the same.")
        if not overwrite:
            raise OpError(f"{destination} already exists. Set overwrite=true to replace it.")
    os.makedirs(os.path.dirname(destination) or "/", exist_ok=True)
    return destination


def op_copy(source, destination, overwrite):
    destination = _destination(source, destination, overwrite)
    if os.path.isdir(source) and not os.path.islink(source):
        shutil.copytree(source, destination, symlinks=True, dirs_exist_ok=overwrite)
    else:
        shutil.copy2(source, destination, follow_symlinks=False)
    return {"source": source, "destination": destination}


def op_move(source, destination, overwrite):
    destination = _destination(source, destination, overwrite)
    if os.path.isdir(destination) and not os.path.islink(destination):
        raise OpError(f"{destination} is an existing directory; delete it first to replace it.")
    shutil.move(source, destination)
    return {"source": source, "destination": destination}


def op_mkdir(path, permissions):
    existed = os.path.isdir(path)
    os.makedirs(path, exist_ok=True)
    if permissions:
        os.chmod(path, int(permissions, 8))
    return {"path": path, "created": not existed}


def op_metadata(path, checksum):
    st = os.lstat(path)
    result = _entry(path)
    result.update({
        "permissions": oct(stat.S_IMODE(st.st_mode))[2:],
        "owner": _name(pwd.getpwuid, st.st_uid), "group": _name(grp.getgrgid, st.st_gid),
        "inode": st.st_ino, "links": st.st_nlink,
        "accessed": _iso(st.st_atime), "changed": _iso(st.st_ctime),
        "description": subprocess.run(["file", "-b", path], capture_output=True, text=True).stdout.strip(),
    })
    if checksum and result["type"] == "file":
        with open(path, "rb") as f:
            result["sha256"] = hashlib.file_digest(f, "sha256").hexdigest()
    return result


def op_search(path, name, content, ignore_case, limit):
    if not os.path.exists(path):
        raise OpError(f"No such file or directory: {path}")
    if content is None:
        if not name:
            raise OpError("Give a name pattern, a content pattern, or both.")
        fold = str.lower if ignore_case else str
        found = (p for p in _walk(path) if fnmatch.fnmatchcase(fold(os.path.basename(p)), fold(name)))
        matches = [_entry(p) for p in itertools.islice(found, limit + 1)]
        return {"matches": matches[:limit], "count": min(len(matches), limit), "truncated": len(matches) > limit}

    command = ["rg", "--json", "--hidden", "--no-ignore", "--no-messages"]
    if ignore_case:
        command.append("--ignore-case")
    if name:
        command += ["--glob", name]
    if path == "/":
        for virtual in VIRTUAL_FILESYSTEMS:
            command += ["--glob", f"!{virtual}/**"]
    process = subprocess.Popen([*command, "-e", content, "--", path], cwd="/",
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    matches, truncated = [], False
    for raw in process.stdout:
        event = json.loads(raw)
        if event["type"] != "match":
            continue
        if len(matches) == limit:
            truncated = True
            process.kill()
            break
        data = event["data"]
        matches.append({"path": data["path"].get("text", "?"), "line": data["line_number"],
                        "text": data["lines"].get("text", "").rstrip("\n")[:500]})
    error = process.stderr.read().decode("utf-8", "replace")
    if process.wait() == 2 and not matches and error:
        raise OpError(f"Search failed: {error.strip()}")
    return {"matches": matches, "count": len(matches), "truncated": truncated}


def op_archive_create(sources, archive):
    formats = {".tar.gz": "w:gz", ".tgz": "w:gz", ".tar.bz2": "w:bz2", ".tar.xz": "w:xz", ".tar": "w"}
    os.makedirs(os.path.dirname(archive) or "/", exist_ok=True)
    for source in sources:
        os.lstat(source)
    if archive.endswith(".zip"):
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
            for source in sources:
                parent = os.path.dirname(source.rstrip("/"))
                members = [source, *_walk(source)] if os.path.isdir(source) else [source]
                for member in members:
                    if os.path.realpath(member) != os.path.realpath(archive):
                        z.write(member, os.path.relpath(member, parent))
            names = z.namelist()
    else:
        mode = next((m for suffix, m in formats.items() if archive.endswith(suffix)), None)
        if mode is None:
            raise OpError(f"Unknown archive type. Use .zip or one of: {', '.join(formats)}")
        skip = os.path.realpath(archive).lstrip("/")
        with tarfile.open(archive, mode) as t:
            for source in sources:
                parent = os.path.dirname(os.path.realpath(source))
                t.add(source, os.path.basename(source.rstrip("/")),
                      filter=lambda m, p=parent: None if os.path.join(p, m.name).lstrip("/") == skip else m)
            names = t.getnames()
    return {"archive": archive, "size": os.path.getsize(archive), "members": len(names)}


def op_archive_extract(archive, destination):
    os.makedirs(destination, exist_ok=True)
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as z:
            z.extractall(destination)
            names = z.namelist()
    elif tarfile.is_tarfile(archive):
        with tarfile.open(archive) as t:
            t.extractall(destination, filter="data")
            names = t.getnames()
    else:
        raise OpError(f"{archive} is not a zip or tar archive. For 7z, rar and others use `7z x`.")
    return {"archive": archive, "destination": destination, "members": len(names), "first_members": names[:50]}


# --- system ------------------------------------------------------------------------------


def op_system():
    import psutil

    with open("/etc/os-release") as f:
        release = dict(line.rstrip().replace('"', "").split("=", 1) for line in f if "=" in line)
    packages = subprocess.run(["dpkg-query", "-f", ".", "-W"], capture_output=True).stdout
    venv_python = subprocess.run(["python", "--version"], capture_output=True, text=True).stdout.strip()
    started = psutil.Process(1).create_time()
    return {
        "os": release.get("PRETTY_NAME"), "version": release.get("VERSION"),
        "kernel": platform.release(), "architecture": platform.machine(), "hostname": socket.gethostname(),
        "user": _name(pwd.getpwuid, os.getuid()), "uid": os.getuid(),
        "cpus": len(os.sched_getaffinity(0)), "memory_total_bytes": psutil.virtual_memory().total,
        "container_started": _iso(started), "uptime_seconds": int(time.time() - started),
        "installed_packages": len(packages), "python": venv_python,
        "shells": [s for s in ("bash", "zsh", "sh", "dash", "fish", "pwsh") if shutil.which(s)],
        "workspace": "/workspace", "time": _iso(time.time()),
    }


def op_processes(pid, filter, sort, limit):
    import psutil

    if pid is not None:
        try:
            p = psutil.Process(pid)
            p.cpu_percent()
            time.sleep(0.2)
            with p.oneshot():
                return {"processes": [{
                    "pid": pid, "parent_pid": p.ppid(), "name": p.name(), "command": " ".join(p.cmdline()),
                    "user": p.username(), "status": p.status(), "cwd": p.cwd(),
                    "cpu_percent": p.cpu_percent(), "memory_bytes": p.memory_info().rss,
                    "threads": p.num_threads(), "started": _iso(p.create_time()),
                    "open_files": [f.path for f in p.open_files()][:50],
                    "children": [c.pid for c in p.children()],
                }], "total": 1}
        except psutil.NoSuchProcess:
            raise OpError(f"No process with PID {pid}.")
    processes = [p for p in psutil.process_iter() if p.pid != os.getpid()]
    for p in processes:
        try:
            p.cpu_percent()
        except psutil.Error:
            pass
    time.sleep(0.2)
    rows = []
    for p in processes:
        try:
            with p.oneshot():
                command = " ".join(p.cmdline()) or f"[{p.name()}]"
                if filter and filter.lower() not in command.lower():
                    continue
                rows.append({"pid": p.pid, "parent_pid": p.ppid(), "user": p.username(), "status": p.status(),
                             "cpu_percent": p.cpu_percent(), "memory_bytes": p.memory_info().rss,
                             "started": _iso(p.create_time()), "command": command[:500]})
        except psutil.Error:
            pass
    key = {"cpu": "cpu_percent", "memory": "memory_bytes", "pid": "pid"}[sort]
    rows.sort(key=lambda r: r[key], reverse=sort != "pid")
    return {"processes": rows[:limit], "total": len(rows)}


def op_disk(path):
    import psutil

    mounts = []
    for mountpoint in dict.fromkeys(["/", "/workspace", "/root", "/opt/python", *([path] if path else [])]):
        if os.path.exists(mountpoint):
            usage = psutil.disk_usage(mountpoint)
            mounts.append({"path": mountpoint, "total_bytes": usage.total, "used_bytes": usage.used,
                           "free_bytes": usage.free, "percent": usage.percent})
    result = {"filesystems": mounts}
    if path:
        du = subprocess.run(["du", "-xb", "--max-depth=1", path], capture_output=True, text=True).stdout
        sizes = [line.split("\t", 1) for line in du.splitlines()]
        result["directory_sizes"] = sorted(
            ({"path": p, "bytes": int(n)} for n, p in sizes), key=lambda r: -r["bytes"])[:50]
    return result


def op_network(host):
    import psutil

    addresses, stats = psutil.net_if_addrs(), psutil.net_if_stats()
    counters = psutil.net_io_counters(pernic=True)
    families = {socket.AF_INET: "ipv4", socket.AF_INET6: "ipv6", psutil.AF_LINK: "mac"}
    interfaces = [{
        "name": name, "up": stats[name].isup if name in stats else None,
        "addresses": [{"type": families.get(a.family, str(a.family)), "address": a.address,
                       "netmask": a.netmask} for a in found],
        "bytes_sent": counters[name].bytes_sent if name in counters else None,
        "bytes_received": counters[name].bytes_recv if name in counters else None,
    } for name, found in addresses.items()]
    routes = subprocess.run(["ip", "-j", "route"], capture_output=True, text=True).stdout
    with open("/etc/resolv.conf") as f:
        nameservers = re.findall(r"^nameserver\s+(\S+)", f.read(), re.M)
    listening = [{"address": c.laddr.ip, "port": c.laddr.port, "pid": c.pid,
                  "protocol": "tcp" if c.type == socket.SOCK_STREAM else "udp"}
                 for c in psutil.net_connections("inet")
                 if c.status == psutil.CONN_LISTEN or (c.type == socket.SOCK_DGRAM and not c.raddr)]
    check = {"host": host}
    try:
        started = time.monotonic()
        check["resolved"] = sorted({i[4][0] for i in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)})
        check["dns_ms"] = round((time.monotonic() - started) * 1000, 1)
        started = time.monotonic()
        socket.create_connection((host, 443), timeout=5).close()
        check["tcp_443_ms"] = round((time.monotonic() - started) * 1000, 1)
        check["reachable"] = True
    except OSError as error:
        check.update(reachable=False, error=str(error))
    return {"interfaces": interfaces, "routes": json.loads(routes or "[]"), "nameservers": nameservers,
            "listening": listening, "connectivity": check}


# --- entry point -------------------------------------------------------------------------


def main():
    if sys.argv[1:] == ["--ping"]:
        return
    length = int(sys.stdin.buffer.readline())
    request = json.loads(sys.stdin.buffer.read(length))
    try:
        reply = {"ok": True, "result": globals()["op_" + request["op"]](**request["params"])}
    except OpError as error:
        reply = {"ok": False, "error": str(error)}
    except OSError as error:
        where = f": {error.filename}" if error.filename else ""
        reply = {"ok": False, "error": f"{error.strerror or error}{where}"}
    except Exception as error:
        reply = {"ok": False, "error": f"{type(error).__name__}: {error}"}
    sys.stdout.write(json.dumps(reply))


if __name__ == "__main__":
    main()
