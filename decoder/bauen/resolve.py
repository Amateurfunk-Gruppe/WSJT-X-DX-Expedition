import re, os, subprocess, sys, glob
SRC='/home/claude/wsjtx-src/lib'
FC=sys.argv[1] if len(sys.argv)>1 else 'gfortran'
OUT=sys.argv[2] if len(sys.argv)>2 else 'build/linux'
os.makedirs(OUT, exist_ok=True)
# index definitions
defs={}
for d in [SRC+'/ft8', SRC, SRC+'/77bit']:
    for f in sorted(glob.glob(d+'/*.f90')):
        try: t=open(f,errors='ignore').read()
        except: continue
        for m in re.finditer(r'^\s*(?:(?:real|integer|logical|complex|character)\S*\s+)?(?:recursive\s+)?(subroutine|function)\s+(\w+)', t, re.M|re.I):
            defs.setdefault(m.group(2).lower(), f)
mods=[SRC+'/crc.f90', SRC+'/fftw3mod.f90', SRC+'/packjt.f90', SRC+'/77bit/packjt77.f90', SRC+'/timer_module.f90',
      'src/dxm_flags.f90', SRC+'/ft8/ft8_a7.f90', 'src/ft8_decode_dxm.f90', 'src/dxm_ft8.f90']
files=list(mods)+['src/ft8b_dxm.f90','src/stdcall.f90',SRC+'/ft2/gfsk_pulse.f90','src/crc14.c']
skip={SRC+'/ft8/ft8b.f90', SRC+'/ft8_decode.f90'}
FFLAGS=['-O2','-fbounds-check' if '--debug' in sys.argv else '-O2','-fno-second-underscore','-ffree-line-length-none','-fno-range-check','-w',
        '-I'+SRC,'-I'+SRC+'/ft8','-I'+SRC+'/77bit','-J'+OUT]
LIBS=sys.argv[3].split() if len(sys.argv)>3 else ['-lfftw3f']
for it in range(40):
    objs=[]
    for f in files:
        o=os.path.join(OUT, os.path.basename(f).replace('.f90','.o').replace('.c','_c.o'))
        if not os.path.exists(o) or os.path.getmtime(o)<os.path.getmtime(f):
            cmd=[FC.replace('gfortran','gcc'),'-O2','-c',f,'-o',o] if f.endswith('.c') else [FC,'-c',f,'-o',o]+FFLAGS
            r=subprocess.run(cmd,capture_output=True,text=True)
            if r.returncode: print('COMPILE FAIL',f); print(r.stderr[-3000:]); sys.exit(1)
        objs.append(o)
    exe=os.path.join(OUT,'dxm_ft8'+('.exe' if 'mingw' in FC else ''))
    r=subprocess.run([FC,'-o',exe]+objs+LIBS,capture_output=True,text=True)
    if r.returncode==0: print('LINK OK',exe,len(files),'files'); break
    und=set(re.findall(r"undefined reference to `(\w+?)_?'",r.stderr))
    add=[]
    for u in sorted(und):
        f=defs.get(u.lower()) or defs.get(u.lower().rstrip('_'))
        if f and f not in files and f not in skip: add.append(f)
        elif not f: print('UNRESOLVED',u)
    if not add: print(r.stderr[-3000:]); sys.exit(1)
    print('adding',[os.path.relpath(a,SRC) for a in add]); files+=add
open(os.path.join(OUT,'files.txt'),'w').write('\n'.join(files))
