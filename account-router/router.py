#!/usr/bin/env python3
"""Local CLI adapter for the Herdr desktop mod. Standard library only."""
import concurrent.futures as cf
import datetime as dt
import fcntl
import uuid
import json
import os
from pathlib import Path
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time

from monitor import small_json, snapshot

HOME = Path.home()
ROOT = HOME / '.config' / 'herdr-account-router'
JOBS = ROOT / 'jobs'
SETTINGS = small_json(ROOT / 'config.json')
CLAUDE = {'A': HOME/'.claude'}
CODEX = {'X': HOME/'.codex'}
GEMINI = {'G':HOME}
DEFAULTS = {'A':'Claude A','X':'Codex A','G':'Gemini'}
# Preserve profiles created by the original fixed-slot preview without moving their files.
for tag, directory, title in [('A00000000000b','claude-b','Claude B'),
                              ('A00000000000c','claude-c','Claude C'),
                              ('X00000000000b','codex-y','Codex B')]:
    legacy = ROOT/directory
    if legacy.is_dir() and not legacy.is_symlink():
        (CLAUDE if tag.startswith('A') else CODEX)[tag] = legacy
        DEFAULTS[tag] = title
REGISTRY = ROOT/'profiles.json'


def label(value):
    if not isinstance(value,str) or not re.fullmatch(r'[\w .()-]{1,18}',value.strip()):
        raise ValueError('名稱請使用 1 到 18 個文字、數字、空格或 . _ - ( )。')
    return value.strip()


def profiles():
    if not REGISTRY.exists():
        return {}
    data = small_json(REGISTRY,1048576)
    if not data:
        raise ValueError('無法讀取帳戶清單，已保留原檔。')
    for tag, row in data.items():
        if tag not in DEFAULTS and not re.fullmatch('[AXG][0-9a-f]{12}',tag):
            raise ValueError('帳戶代號無效。')
        if not isinstance(row,dict) or type(row.get('paused'))!=bool or label(row.get('label'))!=row['label']:
            raise ValueError('無法讀取帳戶資料。')
    return data


API_SOURCES = ('byteplus','vercel','vertex','bedrock','openai','anthropic','gemini')
API_PLANS = ROOT/'api-plans.json'


def api_plans():
    if not API_PLANS.exists():
        return {}
    data = small_json(API_PLANS,1048576)
    if not data or not all(isinstance(v,dict) for v in data.values()):
        raise ValueError('API 清單格式異常，已保留原檔。')
    return data


def save_api(change):
    # Planning data only. Do not accept free-form URLs, headers or credential values.
    source=change.get('source')
    if source not in API_SOURCES:
        raise ValueError('請選擇供應商。')
    model=change.get('model','').strip()
    region=change.get('region','').strip()
    billing=label(change.get('billing'))
    title=label(change.get('label'))
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_./:-]{0,95}',model):
        raise ValueError('請填模型或端點代號，不要貼網址或金鑰。')
    if source in ('vertex','bedrock','byteplus') and not region:
        raise ValueError('請填服務區域。')
    if region and not re.fullmatch('[a-z0-9-]{2,35}',region):
        raise ValueError('區域請用小寫英數與連字號。')
    for value in (model,billing,title,region):
        if re.search(r'(?i)(://|^sk-|^AIza|^AKIA|^vck_|[a-zA-Z0-9]{32,})',value):
            raise ValueError('僅能保存設定別名與模型代號。')
    kind=change.get('funding')
    if kind not in ('grant','paid','unknown'):
        raise ValueError('請選擇額度來源。')
    with (ROOT/'profiles.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        plans=api_plans()
        tag=change.get('tag')
        if tag and tag not in plans:
            raise ValueError('設定已變更，請更新。')
        if any(p['label'].casefold()==title.casefold() for k,p in plans.items() if k!=tag):
            raise ValueError('名稱已使用。')
        tag=tag or uuid.uuid4().hex[:12]
        plans[tag]=dict(tag=tag,label=title,source=source,model=model,region=region,
                        billing=billing,funding=kind)
        with tempfile.NamedTemporaryFile('w',dir=ROOT,delete=False) as f:
            json.dump(plans,f)
        os.replace(f.name,API_PLANS)
        return tag


def update_profile(change):
    # Only local labels and routing preferences. Authentication stays in the official CLI.
    with (ROOT/'profiles.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        records = profiles()
        op = change.get('op')
        tag = change.get('tag')
        if op=='add':
            prefix = {'claude':'A','codex':'X','agy':'G'}.get(change.get('tool'))
            if not prefix:
                raise ValueError('請選擇支援的服務。')
            tag = prefix+uuid.uuid4().hex[:12]
        elif tag not in DEFAULTS and tag not in records:
            raise ValueError('帳戶不存在，請更新。')
        row = records.get(tag,dict(label=DEFAULTS.get(tag),paused=False))
        if op in ('add','rename'):
            name = label(change.get('label'))
            existing = {**DEFAULTS,**{t:v['label'] for t,v in records.items()}}
            if any(n.casefold()==name.casefold() for t,n in existing.items() if t!=tag):
                raise ValueError('名稱已使用，請換一個。')
            row['label'] = name
            if 'purpose' in change:
                purpose=change['purpose']
                if purpose:
                    purpose=label(purpose)
                    if len(purpose)>10 or purpose=='未分類':
                        raise ValueError('用途請填 1 到 10 字，留空表示未分類。')
                    row['purpose']=purpose
                else:
                    row.pop('purpose',None)
        elif op=='pause' and type(change.get('paused'))==bool:
            row['paused'] = change['paused']
        else:
            raise ValueError('不支援這個操作。')
        records[tag]=row
        with tempfile.NamedTemporaryFile('w',dir=ROOT,delete=False) as f:
            json.dump(records,f)
        os.replace(f.name,REGISTRY)
        return tag


PROFILES = profiles()
for ident in PROFILES:
    if ident not in DEFAULTS:
        registry = {'A':CLAUDE,'X':CODEX,'G':GEMINI}[ident[0]]
        registry[ident] = ROOT/('profile-'+ident)
TOOLS = {**dict.fromkeys(CLAUDE,'claude'), **dict.fromkeys(CODEX,'codex'), **dict.fromkeys(GEMINI,'agy')}
ACTIONS = {'design','build','verify','review','double','read','handoff'}
STALE = 900


def binary(tool):
    configured = SETTINGS.get('executables', {}).get(tool)
    if configured:
        return str(Path(configured).expanduser())
    return shutil.which(tool) or str(HOME/'.local/bin'/tool)


def location(account):
    return CLAUDE.get(account) or CODEX.get(account) or GEMINI.get(account) or HOME


def environment(account):
    env = os.environ.copy()
    if account in TOOLS:
        parent = str(Path(binary(TOOLS[account])).parent)
        env['PATH'] = os.pathsep.join([parent, str(HOME/'.local/bin'), '/opt/homebrew/bin', env.get('PATH','')])
    if account in CLAUDE:
        env.pop('CLAUDE_CONFIG_DIR', None)
        if account != 'A':
            env['CLAUDE_CONFIG_DIR'] = str(location(account))
        env['CLAUDE_USAGE_LOG'] = str(location(account)/'usage-log/rate-limits.tsv')
    if account in CODEX:
        env['CODEX_ROLE_CODEX'] = binary('codex')
        env['CODEX_HOME'] = str(location(account))
        env.pop('CODEX_SESSIONS_DIR', None)
    if account in GEMINI and account!='G':
        root = GEMINI[account]
        env.update(HOME=str(root),XDG_CONFIG_HOME=str(root/'.config'),
                   XDG_DATA_HOME=str(root/'.local/share'),XDG_CACHE_HOME=str(root/'.cache'))
    return env


def agy_args(tag):
    return ['--no-server'] if tag!='G' else []


def probe(argv, env):
    return subprocess.run(argv, env=env, cwd=HOME, capture_output=True, text=True,
                          errors='replace', timeout=9, stdin=subprocess.DEVNULL)


def epoch(v):
    if isinstance(v, (float, int)):
        return int(v)
    try:
        return int(dt.datetime.fromisoformat(str(v).replace('Z','+00:00')).timestamp())
    except (ValueError, OverflowError):
        return None


def window(key, remaining, reset=None):
    end = epoch(reset)
    if end and end <= time.time():
        return None
    if isinstance(remaining, (float, int)) and 0 <= remaining <= 100:
        return dict(label=key, left=int(remaining), reset=end)
    return None


def claude_limits(payload):
    stamp = int(payload.get('at') or 0)
    if not 0 <= time.time()-stamp < STALE:
        return []
    limits = payload.get('rate_limits') or {}
    rows = []
    for key, name in [('five_hour','5h'),('seven_day','7d'),('spend_limit','plan')]:
        val = limits.get(key) or {}
        used = val.get('used_percentage')
        if isinstance(used,(float,int)):
            rows.append(window(name,100-used,val.get('resets_at')))
    return list(filter(None,rows))


def gemini_limits(raw):
    rows = []
    for line in raw.splitlines():
        parts = line.split('\t')
        if len(parts) < 4 or parts[0]!='Gemini Models':
            continue
        val = parts[2].strip().rstrip('%')
        if val.isdigit():
            label = '7d' if 'week' in parts[1].lower() else '5h' if 'five' in parts[1].lower() else 'plan'
            rows.append(window(label,int(val),parts[3].strip()))
    return list(filter(None,rows))


def codex_limits(payload):
    rate = (payload.get('rateLimitsByLimitId') or {}).get('codex') or payload.get('rateLimits') or {}
    if rate.get('spendControlReached') or rate.get('rateLimitReachedType'):
        return [window('plan',0)]
    rows = []
    for key in ['primary','secondary']:
        val = rate.get(key) or {}
        used = val.get('usedPercent')
        if isinstance(used,(int,float)):
            label = {300:'5h',10080:'7d'}.get(val.get('windowDurationMins'),'plan')
            rows.append(window(label,100-used,val.get('resetsAt')))
    return list(filter(None,rows))


def codex_read(env):
    # Public app-server method; no model turn, transcript access or balance output.
    client = {'name':'herdr-account-router','version':'0.1.0'}
    req = [{'id':1,'method':'initialize','params':{'clientInfo':client}},
           {'method':'initialized'}, {'id':2,'method':'account/rateLimits/read'}]
    p = subprocess.Popen([binary('codex'),'app-server'], cwd=HOME, env=env, stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        p.stdin.write(b''.join((json.dumps(dict(r,jsonrpc='2.0'))+'\n').encode() for r in req))
        p.stdin.flush()
        end, buf = time.monotonic()+7, b''
        while time.monotonic()<end and len(buf)<1048576:
            if not select.select([p.stdout],[],[],max(0,end-time.monotonic()))[0]:
                break
            chunk = os.read(p.stdout.fileno(),65536)
            if not chunk:
                break
            buf += chunk
            while b'\n' in buf:
                row,buf = buf.split(b'\n',1)
                msg = json.loads(row)
                if msg.get('id')==2:
                    return codex_limits(msg.get('result') or {})
        return []
    finally:
        try:
            p.stdin.close()
        except BrokenPipeError:
            pass
        p.stdout.close()
        if p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=1)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()


def inspect_account(tag):
    tool = TOOLS[tag]
    exe, env = binary(tool), environment(tag)
    result = dict(tag=tag, state='unknown', windows=[])
    if PROFILES.get(tag,{}).get('paused'):
        return dict(result,state='paused')
    if not os.access(exe, os.X_OK):
        return dict(result,state='missing')
    if tag not in ('A','X','G') and location(tag).is_symlink():
        return result
    if tag not in DEFAULTS and not location(tag).is_dir():
        return dict(result,state='setup')
    try:
        if tool=='claude':
            if any(env.get(k) for k in ('ANTHROPIC_API_KEY','ANTHROPIC_AUTH_TOKEN','CLAUDE_CODE_OAUTH_TOKEN',
                                       'CLAUDE_CODE_USE_BEDROCK','CLAUDE_CODE_USE_VERTEX','ANTHROPIC_BASE_URL')):
                return dict(result,state='provider')
            auth = json.loads(probe([exe,'auth','status','--json'],env).stdout)
            if not auth.get('loggedIn'):
                return dict(result,state='setup')
            if auth.get('authMethod')!='claude.ai':
                return dict(result,state='provider')
            plan = str(auth.get('subscriptionType','')).lower()
            result['plan'] = plan if plan in ['max','pro','ultra','team','enterprise'] else ''
            payload = small_json(location(tag)/'usage-log/latest.json')
            result['windows'] = claude_limits(payload)
            result['at'] = epoch(payload.get('at'))
        elif tool=='codex':
            if any(env.get(k) for k in ('CODEX_API_KEY','OPENAI_API_KEY','OPENAI_BASE_URL')):
                return dict(result,state='provider')
            r = probe([exe,'login','status'],env)
            if r.returncode:
                return dict(result,state='setup' if 'not logged' in (r.stdout+r.stderr).lower() else 'unknown')
            if 'chatgpt' not in (r.stdout+r.stderr).lower():
                return dict(result,state='provider')
            result['windows'] = codex_read(env)
        else:
            if any(env.get(k) for k in ('GEMINI_API_KEY','GOOGLE_API_KEY')):
                return dict(result,state='provider')
            if probe([exe,*agy_args(tag),'login','--status'],env).returncode:
                return dict(result,state='setup')
            r = probe([exe,*agy_args(tag),'usage'],env)
            if r.returncode==0:
                result['windows'] = gemini_limits(r.stdout)
        result['state']='ready'
    except (OSError, ValueError, AttributeError, TypeError, subprocess.SubprocessError):
        pass
    return result


def accounts():
    with cf.ThreadPoolExecutor(max_workers=3) as pool:
        rows=list(pool.map(inspect_account,TOOLS))
    for row in rows:
        tag=row['tag']
        row.update(label=PROFILES.get(tag,{}).get('label',DEFAULTS.get(tag)),tool=TOOLS[tag],
                   purpose=PROFILES.get(tag,{}).get('purpose',''))
    return dict(rows=rows,at=int(time.time()))


def login(tag):
    root,tool = location(tag),TOOLS[tag]
    if inspect_account(tag)['state']!='setup':
        raise ValueError('Only disconnected profiles can be linked.')
    if tag not in ('A','G','X'):
        root.mkdir(mode=0o700,exist_ok=True)
        if root.is_symlink() or root.parent.resolve()!=ROOT.resolve():
            raise ValueError('Invalid profile folder.')
        if tag in CODEX:
            config = root/'config.toml'
            if not config.exists():
                config.write_text('cli_auth_credentials_store = "file"\nforced_login_method = "chatgpt"\n')
            # Optional local review adapter needs its own role configuration.
            if SETTINGS.get('codexReviewer'):
                source = CODEX['X']/'role-reviewer.config.toml'
                if source.is_file() and not (root/source.name).exists():
                    (root/source.name).symlink_to(source)
        elif tag in CLAUDE and SETTINGS.get('shareClaudeRules'):
            for name in ('CLAUDE.md','agents','model-tiers.json'):
                source = CLAUDE['A']/name
                if source.exists() and not (root/name).exists():
                    (root/name).symlink_to(source)
    args = ['auth','login','--claudeai'] if tool=='claude' else ['login']
    if tag in GEMINI:
        args = [*agy_args(tag),'login']
    os.chdir(location(tag) if tag in GEMINI else HOME)
    os.execve(binary(tool),[binary(tool),*args],environment(tag))


def meter(tag):
    payload = json.load(sys.stdin)
    limits = payload.get('rate_limits') or {}
    rows = {k:{f:v.get(f) for f in ('used_percentage','resets_at')} for k,v in limits.items()
            if k in ('five_hour','seven_day','spend_limit') and isinstance(v,dict)}
    data = dict(at=int(time.time()),rate_limits=rows)
    directory = CLAUDE[tag]/'usage-log'
    directory.mkdir(mode=0o700,exist_ok=True)
    if rows:
        with tempfile.NamedTemporaryFile('w',dir=directory,delete=False) as f:
            json.dump(data,f)
        os.replace(f.name,directory/'latest.json')
    print('Claude '+tag+'  '+('  '.join(w['label']+' '+str(w['left'])+'% left' for w in claude_limits(data)) or '—'))


def claude_options(tag):
    import shlex
    if tag=='A' and SETTINGS.get('existingClaudeMeter'):
        return []
    meter_cmd = ' '.join(shlex.quote(x) for x in (sys.executable,'-B',str(Path(__file__).resolve()),'meter',tag))
    cfg = {'statusLine':{'type':'command','command':meter_cmd}}
    if tag!='A' and SETTINGS.get('shareClaudeRules'):
        src = small_json(CLAUDE['A']/'settings.json')
        for key in ('model','modelSettings','language'):
            if key in src:
                cfg[key]=src[key]
        # Allowlisted policy hooks only. Never copy an account's env or plugin state.
        for event, script in [('PreToolUse','dispatch-guard.py'),('WorktreeCreate','worktree-create.sh'),
                              ('WorktreeRemove','worktree-remove.sh')]:
            groups = []
            for group in src.get('hooks',{}).get(event,[]):
                hooks = [h for h in group.get('hooks',[]) if script in h.get('command','')]
                if hooks:
                    groups.append(dict(group,hooks=hooks))
            if groups:
                cfg.setdefault('hooks',{})[event]=groups
    return ['--settings',json.dumps(cfg)]


def valid_job(job):
    tag,kind = job.get('tag'),job.get('kind')
    allowed = {'review':set(CODEX)|set(GEMINI),'read':set(GEMINI)|set(CLAUDE)}
    if kind not in ACTIONS or tag not in allowed.get(kind,set(CLAUDE)):
        raise ValueError('Invalid task or account.')
    text = job['text']
    if not isinstance(text,str) or not text.strip() or len(text)>4000 or '\0' in text:
        raise ValueError('Enter a short task.')
    if kind=='handoff' and job.get('released') is not True:
        raise ValueError('Pause the previous writer first.')
    return tag,kind,text.strip()


def check_ready(row):
    if row['state']!='ready':
        raise ValueError('Check sign-in in Accounts.')
    tag = row['tag']
    if not row['windows'] and tag not in CLAUDE:
        raise ValueError('Cannot verify quota. Check Accounts and retry.')
    if any(w['left'] < (5 if tag in GEMINI else 1) for w in row['windows']):
        raise ValueError('No available subscription quota. Select another account.')


def command(job, uid, folder, report=None):
    tag,kind,text = valid_job(job)
    tool = TOOLS[tag]
    exe = binary(tool)
    hints = {
        'design':'Plan only. Describe the current behavior and propose a scoped change. Do not edit files.',
        'build':'Follow the project rules. Use this new worktree, implement and verify locally. Review before delivery.',
        'verify':'Verify the requested behavior without changing the product. Distinguish results from anything unverified.',
        'review':'Read-only correctness review. Cite affected files and evidence. Do not edit files.',
        'double':'Coordinate independent read-only reviews by Codex and Gemini under the existing project rules. If Codex has no quota use an independent Claude reviewer and Gemini. Report a missing reviewer as blocked. Verify findings before accepting them. Do not edit files.',
        'read':'Read-only analysis. Use the specified files. Do not edit files.',
        'handoff':'Continue from the approved handoff. Check branch, working tree and prior verification first. Stop if another writer is active.'
    }
    request = hints[kind]+'\nRespect the project policy. Do not purchase credits, deploy or publish without approval.\n\n'+text
    if tool=='claude':
        args = [exe,*claude_options(tag),'--name',f'[{tag}] {kind} {uid[-5:]}']
        if kind=='build':
            args += ['--worktree','router-'+uid]
        if kind in ('read','design'):
            args += ['--permission-mode','plan']
        if kind=='verify':
            if (location(tag)/'agents/verifier.md').is_file():
                args += ['--agent','verifier']
            else:
                args += ['--permission-mode','plan']
        return [*args,request]
    if tool=='codex':
        adapter = SETTINGS.get('codexReviewer')
        if adapter:
            brief = report/'request.md'
            brief.write_text(request)
            return [str(Path(adapter).expanduser()),'reviewer','--dir',str(folder),'--brief',str(brief),
                    '--out',str(report/'review.md')]
        return [exe,'--no-daemon','--sandbox','read-only',request]
    adapter = SETTINGS.get('geminiReader') if tag=='G' else None
    if adapter:
        return [str(Path(adapter).expanduser()),'--read','--cwd',str(folder),'--model',
                'Gemini Neon (XHigh)' if kind=='review' else 'Gemini Neon (High)','--',request]
    return [exe,'--no-server','--mode','plan','-i',request]


def issue(uid):
    if not re.fullmatch('[a-z0-9]{12,38}',uid):
        raise ValueError('Invalid launch ID.')
    ticket = JOBS/(uid+'.json')
    if ticket.is_symlink() or ticket.stat().st_uid!=os.getuid():
        raise ValueError('Invalid ticket.')
    # Atomically consume one request; a second launch cannot re-use this ticket.
    claimed = JOBS/(uid+'.'+str(os.getpid())+'.claimed')
    ticket.rename(claimed)
    try:
        if not -5 < time.time()-claimed.stat().st_mtime < 90:
            raise ValueError('Expired request. Please dispatch again.')
        return small_json(claimed)
    finally:
        claimed.unlink(missing_ok=True)


def launch(uid):
    job = issue(uid)
    tag,kind,_ = valid_job(job)
    folder = Path(job['folder'])
    if not folder.is_absolute() or not folder.is_dir() or not folder.samefile(Path.cwd()):
        raise ValueError('Working folder changed. Reopen the panel.')
    if kind=='build' and subprocess.run(['git','rev-parse','--show-toplevel'],capture_output=True).returncode:
        raise ValueError('Select a Git repository for development.')
    health = snapshot({},False)
    if health['pressure']>=4:
        raise ValueError('Critical memory pressure. Pause before starting more work.')
    if (health['pressure'] != 1 or health['cpu'] >= 85) and job.get('override') is not True:
        raise ValueError('Load changed. Refresh the panel and confirm again.')
    if job.get('purpose','')!=PROFILES.get(tag,{}).get('purpose',''):
        raise ValueError('Account group changed. Check the selected account again.')
    current = inspect_account(tag)
    check_ready(current)
    if not current['windows'] and not job.get('manual'):
        raise ValueError('Quota changed. Refresh the panel and select a profile.')
    env = environment(tag)
    with tempfile.TemporaryDirectory(prefix='herdr-review-') as tmp:
        argv = command(job,uid,folder,Path(tmp))
        if TOOLS[tag]=='codex' and SETTINGS.get('codexReviewer'):
            # The adapter streams the report to this tab. The temporary brief is removed.
            code = subprocess.call(argv,env=env)
            report = Path(tmp)/'review.md'
            if report.is_file():
                print(report.read_text(errors='replace'))
            return code
    os.execve(argv[0],argv,env)


def main(args):
    os.umask(0o077)
    action = args[0]
    if action=='monitor':
        data = snapshot(CLAUDE,codex=CODEX)
        for child in data['kids']:
            child['label']=PROFILES.get(child['account'],{}).get('label',DEFAULTS.get(child['account']))
        print(json.dumps(data))
        return
    if action=='meter' and args[1] in CLAUDE:
        return meter(args[1])
    JOBS.mkdir(parents=True,mode=0o700,exist_ok=True)
    if JOBS.is_symlink() or JOBS.stat().st_uid!=os.getuid() or JOBS.stat().st_mode & 0o077:
        raise ValueError('A private jobs directory is required.')
    if action=='profile':
        try:
            change=issue(args[1])
            save=save_api if change.get('op')=='api' else update_profile
            print(json.dumps(dict(tag=save(change))))
        except ValueError as err:
            print(json.dumps(dict(error=str(err))))
        return
    if action=='plans':
        print(json.dumps(dict(plans=list(api_plans().values()))))
        return
    if action=='accounts':
        for f in JOBS.glob('*.json'):
            if re.fullmatch(r'[a-z0-9]{12,38}\.json',f.name) and time.time()-f.stat().st_mtime>120:
                f.unlink(missing_ok=True)
        print(json.dumps(accounts()))
    elif action=='login' and args[1] in TOOLS:
        login(args[1])
    elif action=='launch':
        return launch(args[1])
    else:
        raise ValueError('Unknown command.')


if __name__=='__main__':
    try:
        sys.exit(main(sys.argv[1:]))
    except ValueError as err:
        print('Account Router:',str(err),file=sys.stderr)
        sys.exit(2)
    except (OSError,KeyError,IndexError,subprocess.SubprocessError) as err:
        print('Account Router: check folder, CLI and profile ('+type(err).__name__+').',file=sys.stderr)
        sys.exit(2)
