"""Apply or undo just the Termux defaults, preserving the installed version."""
from pathlib import Path
import sys, tempfile, os, subprocess
block = Path(__file__).with_name('defaults.sh').read_text()
assert sys.argv[1:] in (['apply'], ['undo'])
changes = []
for name, shell in [('update-julia.sh','bash'), ('.local/bin/julia','sh')]:
    path = Path.home()/name
    content = path.read_text()
    snippet = block.replace('$',r'\$') if shell == 'bash' else block
    anchor = 'unset LD_PRELOAD LD_LIBRARY_PATH\nexport JULIA_SSL_CA_ROOTS_PATH='
    if sys.argv[1] == 'apply':
        if snippet in content: continue
        if content.count(anchor) != 1: raise SystemExit(f'Unexpected wrapper in {path}')
        new = content.replace(anchor, anchor.replace('\n','\n'+snippet))
    else:
        if snippet not in content: continue
        new = content.replace(snippet,'',1)
    subprocess.run([shell,'-n'],input=new,text=True,check=True)
    changes.append((path,new))
for path,new in changes:
    with tempfile.NamedTemporaryFile(dir=path.parent,mode='w',delete=False) as f:
        f.write(new)
    os.chmod(f.name,path.stat().st_mode & 0o777)
    os.replace(f.name,path)
    print('Updated',path)
