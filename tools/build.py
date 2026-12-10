"""Build the English patch into build/ (tools/setup.py first).

  1. hook: build/patches.h (tools/patchgen.py: EXE patches), hook/build.sh -> build/KOEICDA.DLL
     after build/dict.h, the names dictionary (tools/names.py -> build/names.tsv -> hook/mkdict.py)
  2. data files in build/data/: M_MSG.S8 from tl/msg (tools/tl.py build); D_SCE.S8, G_*.s8 later;
     those that differ from orig/ -> diffs in build/SAN8EN.PAK (tools/s8pak.py; the DLL applies them in the game)

usage: .venv/bin/python tools/build.py      then tools/install.py to test in the Steam folder"""
import os, subprocess, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import names, paths, patchgen, s8pak, tl  # noqa: E402


def main():
    os.makedirs(os.path.join(paths.BUILD, 'data'), exist_ok=True)
    patchgen.main()
    names.write()
    subprocess.run([sys.executable, os.path.join(paths.HOOK, 'mkdict.py'), names.OUT,
                    os.path.join(paths.BUILD, 'dict.h')], check=True)
    subprocess.run([os.path.join(paths.HOOK, 'build.sh')], check=True)
    tl.build()
    pack()


def pack():
    data = os.path.join(paths.BUILD, 'data')
    files = []
    for f in sorted(os.listdir(data)):
        new = open(os.path.join(data, f), 'rb').read()
        if new != open(paths.orig(f), 'rb').read():
            files.append((f, new))
    print('SAN8EN.PAK: %d changed data files' % len(files))
    s8pak.make(os.path.join(paths.BUILD, 'SAN8EN.PAK'), files)


if __name__ == '__main__':
    main()
