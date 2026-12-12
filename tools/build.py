"""Build the English patch into build/ (tools/setup.py first).

  1. hook: build/patches.h (tools/patchgen.py: EXE patches), build/dialogs.h (tools/dlg.py: dialog resources), hook/build.sh -> build/KOEICDA.DLL
     after build/dict.h, the names dictionary (tools/names.py -> build/names.tsv -> hook/mkdict.py),
     and build/pinyin.h (tools/pinyin.py: pinyin name input / display, hook/namein.c)
  2. data files in build/data/: M_MSG.S8 from tl/msg (tools/tl.py build), G_*.S8 / BMP screens from tl/gfx.txt (tools/s8gfx.py);
     those that differ from orig/ -> diffs in build/SAN8EN.PAK (tools/s8pak.py; the DLL applies them in the game),
     plus the launcher's English resource DLL (tools/launcher.py, tl/launcher.tsv) as a diff against the launcher EXE

usage: .venv/bin/python tools/build.py      then tools/install.py to test in the Steam folder"""
import os, subprocess, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dlg, launcher, names, paths, patchgen, pinyin, s8gfx, s8pak, tl  # noqa: E402


def main():
    os.makedirs(os.path.join(paths.BUILD, 'data'), exist_ok=True)
    patchgen.main()
    dlg.build()
    names.write()
    subprocess.run([sys.executable, os.path.join(paths.HOOK, 'mkdict.py'), names.OUT,
                    os.path.join(paths.BUILD, 'dict.h')], check=True)
    pinyin.write()
    subprocess.run([os.path.join(paths.HOOK, 'build.sh')], check=True)
    tl.build()
    gfx()
    pack()


def gfx():
    """Redrawn images (tools/s8gfx.py, tl/gfx.txt) -> build/data."""
    files = s8gfx.apply_all()
    for name, data in files.items():
        open(os.path.join(paths.BUILD, 'data', name), 'wb').write(data)
    print('gfx: %d files' % len(files))


def pack():
    data = os.path.join(paths.BUILD, 'data')
    files = []
    for f in sorted(os.listdir(data)):
        new = open(os.path.join(data, f), 'rb').read()
        if new != open(paths.orig(f), 'rb').read():
            files.append((f, new))
    exe = open(paths.orig(s8pak.source(s8pak.LAUNCHER)), 'rb').read()     # Steam's launcher: English resource DLL
    files.append((s8pak.LAUNCHER, launcher.build(exe, launcher.load_tl(os.path.join(paths.TL, 'launcher.tsv')))))
    print('SAN8EN.PAK: %d changed data files' % len(files))
    s8pak.make(os.path.join(paths.BUILD, 'SAN8EN.PAK'), files)


if __name__ == '__main__':
    main()
