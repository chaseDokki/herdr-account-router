import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[1]
sys.path[:0]=[str(BASE),str(BASE/'account-router')]
import install
import monitor
import router


class LocalTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve()
        profiles={'Aaaaa1234aaaa':'one','Abbbb1234bbbb':'two','Xcccc1234cccc':'three','Gdddd1234dddd':'four'}
        for key,val in dict(ROOT=self.root,REGISTRY=self.root/'profiles.json',API_PLANS=self.root/'api-plans.json',
                            SETTINGS={},PROFILES={},JOBS=self.root/'jobs').items():
            update=patch.object(router,key,val)
            update.start()
            self.addCleanup(update.stop)
        for tag,folder in profiles.items():
            group,tool={'A':(router.CLAUDE,'claude'),'X':(router.CODEX,'codex'),'G':(router.GEMINI,'agy')}[tag[0]]
            for data,value in [(group,self.root/folder),(router.TOOLS,tool)]:
                update=patch.dict(data,{tag:value})
                update.start()
                self.addCleanup(update.stop)

    def test_profiles(self):
        with patch.dict(os.environ,{'CLAUDE_CONFIG_DIR':'other','CODEX_HOME':'other'}):
            self.assertNotIn('CLAUDE_CONFIG_DIR',router.environment('A'))
            self.assertNotEqual(router.environment('Aaaaa1234aaaa')['CLAUDE_CONFIG_DIR'],router.environment('Abbbb1234bbbb')['CLAUDE_CONFIG_DIR'])
            self.assertNotEqual(router.environment('X')['CODEX_HOME'],router.environment('Xcccc1234cccc')['CODEX_HOME'])

    def test_provider_mode_excluded(self):
        with patch.object(router,'binary',return_value='/usr/bin/true'),patch.dict(os.environ,
             {'ANTHROPIC_API_KEY':'fixture','GEMINI_API_KEY':'fixture','OPENAI_API_KEY':'fixture'}):
            for tag in ['A','X','G']:
                self.assertEqual(router.inspect_account(tag)['state'],'provider')

    def test_cli_meter(self):
        src={'rate_limits':{'five_hour':{'used_percentage':20,'content':'hide'},'other':{}},'content':'hide'}
        with patch.dict(router.CLAUDE,{'A':self.root}),patch('sys.stdin',io.StringIO(json.dumps(src))),patch('sys.stdout',io.StringIO()):
            router.meter('A')
        dest=(self.root/'usage-log/latest.json')
        self.assertNotIn('hide',dest.read_text())
        row=json.loads(dest.read_text())
        self.assertEqual(router.claude_limits(row)[0]['left'],80)
        row['at']-=901
        self.assertEqual(router.claude_limits(row),[])

    def test_quota(self):
        self.assertEqual(router.codex_limits({'rateLimits':{'primary':{'usedPercent':17,'windowDurationMins':300}}})[0]['left'],83)
        self.assertEqual(router.codex_limits({'rateLimits':{'spendControlReached':True}})[0]['left'],0)
        self.assertEqual(router.gemini_limits('Gemini Models\tweekly\t30%\t-')[0]['left'],30)
        self.assertIsNone(router.window('5h',45,time.time()-1))
        for tag,windows in [('X',[]),('G',[{'left':4}]),('A',[{'left':0}])]:
            with self.assertRaises(ValueError):
                router.check_ready(dict(tag=tag,state='ready',windows=windows))

    def test_argv(self):
        text='$(echo hidden) "task"'
        with patch.object(router,'SETTINGS',{}):
            argv=router.command(dict(kind='build',tag='Aaaaa1234aaaa',text=text),'job1',self.root)
            self.assertIn('--worktree',argv)
            self.assertTrue(argv[-1].endswith(text))
            self.assertIn('read-only',router.command(dict(kind='review',tag='X',text='test'),'job2',self.root))
            self.assertIn('plan',router.command(dict(kind='read',tag='G',text='test'),'job3',self.root))
        for tag,kind in [('A','handoff'),('Xcccc1234cccc','build'),('X','double'),('A','review')]:
            with self.assertRaises(ValueError):
                router.valid_job(dict(kind=kind,tag=tag,text='test'))

    def test_atomic_ticket(self):
        uid='abcdefgh12345'
        with patch.object(router,'JOBS',self.root):
            ticket=self.root/(uid+'.json')
            ticket.write_text('{"tag":"G"}')
            self.assertEqual(router.issue(uid)['tag'],'G')
            with self.assertRaises(OSError):
                router.issue(uid)
            ticket.write_text('{}')
            os.utime(ticket,(0,0))
            with self.assertRaises(ValueError):
                router.issue(uid)
            self.assertFalse(ticket.exists())
            with self.assertRaises(ValueError):
                router.issue('../not-valid')

    def test_launch_rechecks_load(self):
        job=dict(kind='design',tag='Aaaaa1234aaaa',text='test',folder=str(Path.cwd()),override=True)
        with patch.object(router,'issue',return_value=job),patch.object(router,'snapshot',return_value={'pressure':4}),patch.object(os,'execve') as run:
            with self.assertRaisesRegex(ValueError,'Critical'):
                router.launch('abcdef123456')
            run.assert_not_called()

    def test_app_server_and_launch_with_stubs(self):
        fake=self.root/'codex'
        fake.write_text('#!'+sys.executable+"""
import json,sys,os
if sys.argv[1]=='login':
    print('Logged in using ChatGPT')
elif sys.argv[1]=='app-server':
    for line in sys.stdin:
        if json.loads(line)['method']=='account/rateLimits/read':
            print(json.dumps({'id':2,'result':{'rateLimits':{'primary':{'usedPercent':10}}}}),flush=True)
            break
else:
    print('stub',os.environ['CODEX_HOME'],sys.argv[1:4],sys.argv[-1][-6:])
""")
        fake.chmod(0o700)
        uid='testlaunch123'
        job=dict(kind='review',tag='X',text='sample',folder=str(Path.cwd()))
        (self.root/(uid+'.json')).write_text(json.dumps(job))
        with patch.dict(os.environ,{'PATH':os.defpath},clear=True),patch.object(router,'CODEX',{'X':self.root}),patch.object(router,'JOBS',self.root),patch.object(router,'SETTINGS',{'executables':{'codex':str(fake)}}),patch.object(router,'snapshot',return_value={'pressure':1,'cpu':10}):
            def run(exe,argv,env):
                result=subprocess.check_output(argv,env=env,text=True)
                self.assertIn('read-only',result)
                self.assertIn(str(self.root),result)
                self.assertIn('sample',result)
            with patch.object(os,'execve',side_effect=run) as start:
                router.launch(uid)
                start.assert_called_once()

    def test_monitor(self):
        table=monitor.processes('501 10 11 99.1 1024 01:00 /bin/node\n501 11 10 0 20 00:05 claude\n502 1 0 4 4 0 nope',501)
        self.assertEqual(table[10]['mb'],1)
        self.assertNotIn(1,table)
        self.assertEqual(list(monitor.ancestry(10,table)),[10,11])
        self.assertEqual(monitor.ports('p12\nn*:9000\nn127.0.0.1:9000\np31\nn[::1]:5173'),{12:{9000},31:{5173}})
        d=self.root/'sessions'
        d.mkdir()
        (d/'11.json').write_text(json.dumps(dict(sessionId='session',pid=11,cwd='/example')))
        sub=self.root/'projects/-example/session/subagents'
        sub.mkdir(parents=True)
        (sub/'agent-test.meta.json').write_text('{"agentType":"audit"}')
        (sub/'agent-closed.meta.json').write_text('{"finished":true}')
        (sub/'agent-test.jsonl').write_text('never include transcript')
        kids=monitor.children({'Aaaaa1234aaaa':self.root},table,time.time())
        self.assertEqual(len(kids),1)
        self.assertEqual(kids[0]['tree'],[11,10])
        self.assertNotIn('transcript',str(kids))
        self.assertEqual(monitor.children({'Aaaaa1234aaaa':self.root},{},time.time()),[])

    def test_codex_metadata(self):
        db=sqlite3.connect(self.root/'state_5.sqlite')
        db.executescript("""CREATE TABLE threads (id,updated_at,archived);
            CREATE TABLE thread_spawn_edges (parent_thread_id,child_thread_id,status);
            INSERT INTO threads VALUES ('aaaaaaaa',1,0),('bbbbbbbb',90000,0),('cccccccc',1,0),('dddddddd',95000,1);
            INSERT INTO thread_spawn_edges VALUES ('aaaaaaaa','bbbbbbbb','open'),('aaaaaaaa','cccccccc','open'),
                ('aaaaaaaa','aaaaaaaa','closed'),('aaaaaaaa','dddddddd','open');""")
        db.close()
        kids,old=monitor.codex_children({'X':self.root},100000,[])
        self.assertEqual(old,1)
        self.assertEqual([k['ref'] for k in kids],['bbbbbbbb'])

    def test_install(self):
        (self.root/'mods').mkdir()
        layouts=self.root/'layouts'
        layouts.mkdir()
        path=layouts/'base.json'
        data='{"id":"sidebar","type":"column","children":[{"id":"sidebar-footer"}]}'
        path.write_text(data)
        for _ in range(2):
            self.assertEqual(install.install(self.root,'base'),'base-router')
        self.assertEqual(path.read_text(),data)
        copy=layouts/'base-router.json'
        self.assertEqual(json.loads(copy.read_text())['children'][0]['content']['mod'],'account-router')
        copy.write_text('changed')
        with self.assertRaises(ValueError):
            install.install(self.root,'base')
        self.assertEqual(copy.read_text(),'changed')
        with self.assertRaises(ValueError):
            install.install(self.root,'../x')


    def test_profile_lifecycle(self):
        for tool in ['claude','codex','agy']:
            tag=router.update_profile(dict(op='add',tool=tool,label=tool))
            self.assertTrue(tag.startswith(dict(claude='A',codex='X',agy='G')[tool]))
            router.update_profile(dict(op='rename',tag=tag,label=tool+' two'))
            router.update_profile(dict(op='pause',tag=tag,paused=True))
            self.assertEqual(router.profiles()[tag],dict(label=tool+' two',paused=True))
            with self.assertRaises(ValueError):
                router.update_profile(dict(op='add',tool='codex',label=tool.upper()+' TWO'))
            router.update_profile(dict(op='pause',tag=tag,paused=False))
            self.assertFalse(router.profiles()[tag]['paused'])
        self.assertFalse(router.REGISTRY.stat().st_mode & 0o077)
        for bad in ('','a/b','*','a'*19):
            with self.assertRaises(ValueError):
                router.update_profile(dict(op='add',tool='claude',label=bad))

    def test_new_sign_in_is_separate(self):
        for tag in ['Aaaaa1234aaaa','Xcccc1234cccc','Gdddd1234dddd']:
            with patch.object(router,'inspect_account',return_value={'state':'setup'}),patch.object(os,'chdir'),patch.object(os,'execve') as login:
                router.login(tag)
                exe,argv,env=login.call_args.args
                self.assertIn('login',argv)
                if tag in router.GEMINI:
                    self.assertIn('--no-server',argv)
                    self.assertEqual(env['HOME'],str(router.location(tag)))
                    self.assertNotEqual(env['HOME'],router.environment('G')['HOME'])
                if tag in router.CODEX:
                    self.assertIn('chatgpt',(router.location(tag)/'config.toml').read_text())
        with patch.dict(router.PROFILES,{'G':{'paused':True}}):
            self.assertEqual(router.inspect_account('G')['state'],'paused')

    def test_api_plans_never_route(self):
        base=dict(model='provider/model-v1',region='us-west-2',billing='Team',funding='grant')
        for source in router.API_SOURCES:
            tag=router.save_api(dict(base,label=source,source=source,extra='ignored'))
            self.assertNotIn(tag,router.TOOLS)
            self.assertNotIn('extra',router.api_plans()[tag])
            with self.assertRaises(ValueError):
                router.valid_job(dict(tag=tag,kind='read',text='summary'))
        self.assertEqual(len(router.api_plans()),7)
        self.assertFalse(router.API_PLANS.stat().st_mode & 0o077)
        for entry in [dict(model='https://example.com'),dict(region=''),dict(funding='auto'),dict(model='a'*40)]:
            with self.assertRaises(ValueError):
                router.save_api({**base,**entry,'label':'new','source':'vertex'})

    def test_profiles_via_cli(self):
        script=BASE/'account-router/router.py'
        env={'HOME':str(self.root),'PATH':os.defpath}
        def cli(*args):
            return json.loads(subprocess.check_output([sys.executable,'-B',str(script),*args],env=env,cwd=self.root))
        self.assertEqual(cli('plans')['plans'],[])
        cfg=self.root/'.config/herdr-account-router'
        (cfg/'config.json').write_text(json.dumps({'executables':{t:'/usr/bin/false' for t in ['agy','codex','claude']}}))
        for i,tool in enumerate(['claude','codex','agy']):
            uid='addaccount000'+str(i)
            (cfg/'jobs'/(uid+'.json')).write_text(json.dumps(dict(op='add',tool=tool,label='New '+tool)))
            tag=cli('profile',uid)['tag']
            self.assertFalse((cfg/'jobs'/(uid+'.json')).exists())
            row=next(r for r in cli('accounts')['rows'] if r['tag']==tag)
            self.assertEqual(row['tool'],tool)
            self.assertEqual(row['state'],'setup')


    def test_upgrade_legacy_profiles_rename_reload_and_pause(self):
        cli=BASE/'account-router/router.py'
        env={'HOME':str(self.root),'PATH':os.defpath}
        cfg=self.root/'.config/herdr-account-router'
        cfg.mkdir(parents=True)
        stub=self.root/'cli-stub'
        stub.write_text('#!'+sys.executable+"""
import json,sys
if sys.argv[1]=='auth':
    print(json.dumps(dict(loggedIn=True,authMethod='claude.ai',subscriptionType='max')))
else:
    sys.exit(1)
""")
        stub.chmod(0o700)
        (cfg/'config.json').write_text(json.dumps(dict(executables={k:str(stub) for k in ['claude','codex','agy']})))
        for directory in ['claude-b','claude-c','codex-y']:
            (cfg/directory).mkdir()
            (cfg/directory/'untouched').write_text(directory)
        def invoke(*args):
            return json.loads(subprocess.check_output([sys.executable,'-B',str(cli),*args],env=env,cwd=self.root))
        def profiles_after_restart():
            return {row['label']:row for row in invoke('accounts')['rows']}
        def change(data):
            uid='renameprofile123'
            (cfg/'jobs'/(uid+'.json')).write_text(json.dumps(data))
            return invoke('profile',uid)
        original=profiles_after_restart()
        self.assertEqual(set(original),{'Claude A','Claude B','Claude C','Codex A','Codex B','Gemini'})
        tag=original['Claude B']['tag']
        self.assertEqual(change(dict(op='rename',tag=tag,label='公司用',purpose='公司')),{'tag':tag})
        updated=profiles_after_restart()
        self.assertEqual(updated['公司用']['tag'],tag)
        self.assertEqual(updated['公司用']['state'],'ready')
        self.assertEqual(updated['公司用']['purpose'],'公司')
        self.assertNotIn('Claude B',updated)
        self.assertEqual(updated['Claude C'],original['Claude C'])
        self.assertIn('error',change(dict(op='rename',tag=tag,label='Claude C')))
        change(dict(op='pause',tag=tag,paused=True))
        self.assertEqual(profiles_after_restart()['公司用']['state'],'paused')
        change(dict(op='pause',tag=tag,paused=False))
        self.assertEqual(profiles_after_restart()['公司用']['state'],'ready')
        for directory in ['claude-b','claude-c','codex-y']:
            self.assertEqual((cfg/directory/'untouched').read_text(),directory)
