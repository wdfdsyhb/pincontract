import shutil
from pathlib import Path
src = Path('fixtures/firmware/renesas-port10')
dst = Path('out/c22-apply')
if dst.exists(): shutil.rmtree(dst)
shutil.copytree(src, dst)
print('ok')
