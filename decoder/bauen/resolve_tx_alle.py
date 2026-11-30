import re, os, subprocess, sys, glob
SRC='/home/claude/wsjtx-src/lib'
FC=sys.argv[1] if len(sys.argv)>1 else 'gfortran'
OUT=sys.argv[2] if len(sys.argv)>2 else 'build/linux'
os.makedirs(OUT, exist_ok=True)
defs={}
moddefs={}
dirs=[SRC+'/ft8', SRC+'/ft4', SRC+'/fst4', SRC+'/qra/q65', SRC, SRC+'/77bit', SRC+'/ft2', SRC+'/wsprd']
for d in dirs:
    for f in sorted(glob.glob(d+'/*.f90'))+sorted(glob.glob(d+'/*.c')):
        try: t=open(f,errors='ignore').read()
        except: continue
        if f.endswith('.c'):
            for m in re.finditer(r'^\w[\w\s\*]*?\b(\w+)\s*\([^;]*\)\s*\{', t, re.M):
                defs.setdefault(m.group(1).lower().rstrip('_'), f)
            continue
        for m in re.finditer(r'^\s*module\s+(\w+)\s*$', t, re.M|re.I):
            moddefs.setdefault(m.group(1).lower(), f)
        for m in re.finditer(r'^\s*(?:(?:real|integer|logical|complex|character)\S*\s+)?(?:recursive\s+)?(subroutine|function)\s+(\w+)', t, re.M|re.I):
            defs.setdefault(m.group(2).lower(), f)
mods=[SRC+'/crc.f90', SRC+'/fftw3mod.f90', SRC+'/packjt.f90', SRC+'/77bit/packjt77.f90', SRC+'/timer_module.f90', SRC+'/jt4.f90', SRC+'/prog_args.f90',
      'src/dxm_tx.f90']
files=list(mods)+[SRC+'/ft2/gfsk_pulse.f90','src/crc14.c']+[SRC+'/qra/q65/'+c for c in ('q65.c','qracodes.c','npfwht.c','pdmath.c','normrnd.c','qra15_65_64_irr_e23.c')]+[SRC+'/ftrsd/'+c for c in ('init_rs.c','encode_rs.c','decode_rs.c')]+[SRC+'/wsprd/nhash.c']
FFLAGS=['-O2','-fno-second-underscore','-ffree-line-length-none','-fno-range-check','-w',
        '-I'+SRC,'-I'+SRC+'/ft8','-I'+SRC+'/ft4','-I'+SRC+'/fst4','-I'+SRC+'/77bit','-I'+SRC+'/qra/q65','-J'+OUT]
LIBS=sys.argv[3].split() if len(sys.argv)>3 else ['-lfftw3f']
for it in range(200):
    objs=[]
    for f in files:
        o=os.path.join(OUT, os.path.basename(f).replace('.f90','.o').replace('.c','_c.o'))
        if not os.path.exists(o) or os.path.getmtime(o)<os.path.getmtime(f):
            cmd=[FC.replace('gfortran','gcc'),'-O2','-c',f,'-o',o,'-I'+os.path.dirname(f)]+(['-DBIGSYM=1'] if os.path.basename(f) in ('init_rs.c','encode_rs.c','decode_rs.c') else []) if f.endswith('.c') else [FC,'-c',f,'-o',o]+FFLAGS
            r=subprocess.run(cmd,capture_output=True,text=True)
            if r.returncode:
                mm=re.search(r"module file .(\w+)\.mod", r.stderr)
                if mm and moddefs.get(mm.group(1).lower()) and moddefs[mm.group(1).lower()] not in files:
                    files.insert(0, moddefs[mm.group(1).lower()]); print('module', mm.group(1)); break
                print('COMPILE FAIL',f); print(r.stderr[-3000:]); sys.exit(1)
        objs.append(o)
    else:
        exe=os.path.join(OUT,'dxm_tx'+('.exe' if 'mingw' in FC else ''))
        r=subprocess.run([FC,'-o',exe]+objs+LIBS,capture_output=True,text=True)
        if r.returncode==0: print('LINK OK',exe,len(files),'files'); break
        und=set(re.findall(r"undefined reference to `(\w+?)_?'",r.stderr))
        add=[]
        for u in sorted(und):
            f=defs.get(u.lower()) or defs.get(u.lower().rstrip('_'))
            if f and f not in files: add.append(f)
            elif not f: print('UNRESOLVED',u)
        if not add: print(r.stderr[-3000:]); sys.exit(1)
        print('adding',[os.path.relpath(a,SRC) for a in add]); files+=add
        continue
    continue
    exe=os.path.join(OUT,'dxm_tx'+('.exe' if 'mingw' in FC else ''))
    r=subprocess.run([FC,'-o',exe]+objs+LIBS,capture_output=True,text=True)
    if r.returncode==0: print('LINK OK',exe,len(files),'files'); break
    und=set(re.findall(r"undefined reference to `(\w+?)_?'",r.stderr))
    add=[]
    for u in sorted(und):
        f=defs.get(u.lower()) or defs.get(u.lower().rstrip('_'))
        if f and f not in files: add.append(f)
        elif not f: print('UNRESOLVED',u)
    if not add: print(r.stderr[-3000:]); sys.exit(1)
    print('adding',[os.path.relpath(a,SRC) for a in add]); files+=add
open(os.path.join(OUT,'files.txt'),'w').write('\n'.join(files))
