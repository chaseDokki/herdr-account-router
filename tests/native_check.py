"""Exercise the native render paths in temporary copies. No tabs, login or dispatch."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

SOURCE=Path(__file__).resolve().parents[1]/'account-router'


def main():
    subprocess.run(['herdr-app','check',str(SOURCE)],check=True)
    with tempfile.TemporaryDirectory() as work:
        for mode in ['add','api','job','accounts','rename','plans','kids','idle','services']:
            target=Path(work)/mode
            target.mkdir()
            for file in ['mod.json','logic.js']:
                shutil.copyfile(SOURCE/file,target/file)
            code=(SOURCE/'main.js').read_text()
            header='this.page = props()?.page || "overview"'
            check='if (checking()) return'
            assert header in code and check in code
            page='accounts' if mode=='rename' else mode
            code=code.replace(header,'this.page = '+json.dumps(page),1)
            fixture="""if (checking()) {
              this.snap={at:Date.now()/1000,pressure:1,cpu:20,warnings:[],older:2,
                services:[{name:'node',pid:10,mb:15,cpu:10,ports:[3100],tree:[10]}],
                kids:[{account:'A',owner:10,ref:'test',role:'scout',age:1000}]}
              this.rows=[{tag:'A',label:'Example',purpose:'Work',state:'ready',windows:[{label:'7d',left:54}]}]
              this.updated=this.snap.at
              this.plans=[{tag:'draft',source:'vercel',model:'example',label:'Example',billing:'Test',funding:'unknown',region:''}]
              %s
              return
            }""" % ('this.editProfile(this.rows[0],cx)' if mode=='rename' else '')
            (target/'main.js').write_text(code.replace(check,fixture,1))
            subprocess.run(['herdr-app','check',str(target)],check=True)


if __name__=='__main__':
    main()
