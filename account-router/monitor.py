"""Read-only macOS process snapshots. No command arguments or transcript content."""
import json
import os
import re
import subprocess
import time
import sqlite3
from pathlib import Path

DEV = re.compile(r'^(node|nodejs|next-server.*|bun|deno|npm|pnpm|vite|docker.*|com.docker.*|postgres|redis-server|ruby|java|go|python[0-9.]*|uvicorn|playwright.*|chrome-headless-shell|chromedriver|claude.*|codex.*|agy|gemini|mcp-.*|watchman|esbuild|tsx)$', re.I)


def output(args, allow_empty=False):
    r = subprocess.run(args, capture_output=True, text=True, errors='replace', timeout=4)
    if r.returncode != 0 and not (allow_empty and r.returncode == 1 and not r.stderr.strip()):
        raise OSError(args[0])
    return r.stdout


def ports(raw):
    result = {}
    pid = None
    for row in raw.splitlines():
        if row.startswith('p') and row[1:].isdigit():
            pid = int(row[1:])
        if pid and row.startswith('n'):
            m = re.search(r':(\d+)$', row)
            if m:
                result.setdefault(pid, set()).add(int(m[1]))
    return result


def processes(raw, uid):
    table = {}
    for line in raw.splitlines():
        f = line.split(None, 6)
        if len(f) != 7 or f[0] != str(uid):
            continue
        try:
            pid = int(f[1])
            name = os.path.basename(f[6])
            # Some runtimes set their process title to the full invocation.
            name = name.split()[0][:45] if name else '?'
            table[pid] = dict(pid=pid, parent=int(f[2]), cpu=round(float(f[3]), 1),
                              mb=round(int(f[4]) / 1024, 1), age=f[5], name=name)
        except (ValueError, IndexError):
            continue
    return table


def ancestry(pid, table):
    seen = set()
    while pid in table and pid not in seen and len(seen) < 48:
        seen.add(pid)
        yield pid
        pid = table[pid]['parent']


def project_dir(cwd):
    return re.sub('[^a-zA-Z0-9]', '-', cwd)


def small_json(p, limit=65536):
    try:
        if p.is_symlink() or p.stat().st_size > limit:
            return {}
        obj = json.loads(p.read_text())
        return obj if isinstance(obj, dict) else {}
    except (OSError, ValueError):
        return {}


def children(roots, table, now):
    found = []
    for tag, root in roots.items():
        sessions = root / 'sessions'
        if not sessions.is_dir():
            continue
        try:
            files = [sessions / (str(pid)+'.json') for pid, proc in table.items()
                     if proc['name'].lower().startswith('claude')]
            # Only live CLI session indexes. No search of historic project trees.
            for f in files:
                if not f.is_file():
                    continue
                s = small_json(f)
                sid, pid, cwd = s.get('sessionId'), s.get('pid'), s.get('cwd')
                if (not isinstance(sid, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{4,90}', sid)
                        or not isinstance(pid, int) or str(pid) != f.stem or not isinstance(cwd, str)):
                    continue
                folder = root / 'projects' / project_dir(cwd) / sid / 'subagents'
                if not folder.is_dir() or folder.is_symlink():
                    continue
                for fmeta in folder.glob('agent-*.meta.json'):
                    info = small_json(fmeta)
                    if not info or info.get('finished') is True:
                        continue
                    stem = fmeta.name[:-10]
                    if not re.fullmatch('agent-[A-Za-z0-9_-]{1,100}', stem):
                        continue
                    try:
                        updated = fmeta.stat().st_mtime
                        transcript = folder / (stem+'.jsonl')
                        if transcript.is_file():
                            updated = max(updated, transcript.stat().st_mtime)
                    except OSError:
                        continue
                    role = info.get('agentType')
                    if not isinstance(role, str) or not re.fullmatch(r'[\w:.-]{1,50}', role):
                        role = 'agent'
                    found.append(dict(account=tag, owner=pid, ref=stem[6:14],
                                      tree=list(ancestry(pid,table)), role=role, age=max(0, int(now-updated))))
        except OSError:
            continue
    return sorted(found, key=lambda a: a['age'])


def codex_children(roots, now, warnings):
    # This local index records open relationships, not proof of a live process.
    recent, older = [], 0
    for tag, root in roots.items():
        db = root / 'state_5.sqlite'
        if not db.is_file() or db.is_symlink():
            continue
        try:
            conn = sqlite3.connect(db.as_uri()+'?mode=ro', uri=True, timeout=0.2)
            try:
                query = """SELECT substr(c.id,1,8), substr(p.id,1,8), c.updated_at
                    FROM thread_spawn_edges e JOIN threads c ON c.id=e.child_thread_id
                    JOIN threads p ON p.id=e.parent_thread_id
                    WHERE e.status='open' AND c.archived=0 AND p.archived=0"""
                for ref, parent, stamp in conn.execute(query):
                    if not isinstance(stamp,int) or not all(re.fullmatch('[a-fA-F0-9]{8}',v or '') for v in (ref,parent)):
                        continue
                    age = max(0, int(now-stamp))
                    if age>=86400:
                        older += 1
                        continue
                    recent.append(dict(account=tag, thread=parent, ref=ref, role='subagent', age=age))
            finally:
                conn.close()
        except sqlite3.Error:
            warnings.append('Codex 子任務索引不可用')
    return recent, older


def snapshot(roots, detail=True, codex=None):
    table = processes(output(['/bin/ps','-axo','uid=,pid=,ppid=,pcpu=,rss=,etime=,comm=']), os.getuid())
    if not table:
        raise OSError('Process list unavailable')
    warnings = []
    listening = {}
    if detail:
        try:
            listening = ports(output(['/usr/sbin/lsof','-nP','-a','-u',str(os.getuid()),
                                      '-iTCP','-sTCP:LISTEN','-Fpn'], True))
        except (OSError, subprocess.SubprocessError):
            warnings.append('無法讀取服務連接埠')
    try:
        pressure = int(output(['/usr/sbin/sysctl','-n','kern.memorystatus_vm_pressure_level']).strip())
    except (ValueError, OSError, subprocess.SubprocessError):
        pressure = 0
        warnings.append('記憶體壓力未知')
    services = []
    for pid, p in (table.items() if detail else []):
        if pid == os.getpid() or not (pid in listening or DEV.fullmatch(p['name'])):
            continue
        services.append(dict(**p, ports=sorted(listening.get(pid, [])), tree=list(ancestry(pid, table))))
    services.sort(key=lambda p: (-p['mb'], -p['cpu']))
    now = time.time()
    kids = children(roots,table,now) if detail else []
    recent, older = codex_children(codex or {},now,warnings) if detail else ([],0)
    return dict(at=int(now), pressure=pressure, warnings=warnings, older=older,
                cpu=round(sum(p['cpu'] for p in table.values()) / (os.cpu_count() or 1),1),
                services=services, kids=sorted(kids+recent, key=lambda k:k["age"]))
