"""Install the build into the Steam game folder (testing), or restore the original files.

  install.py [STEAM_FOLDER]            build/KOEICDA.DLL -> koeicda.dll (Koei's DLL kept as
                                       koeicda_orig.dll: our CDAudio exports forward to it);
                                       build/SAN8EN.PAK (diffs of the changed data files: the DLL
                                       writes the patched copies to english/ at game start)
  install.py --restore [STEAM_FOLDER]  put the clean files from orig/ back, remove koeicda_orig.dll,
                                       SAN8EN.PAK, english/ and San8WPK_LauncherLOC.dll (the launcher's
                                       English resources, written by the DLL at game start)
  install.py --log on|off [FOLDER]     create/remove TEXTLOG.TXT (the hook's text log)
  install.py --testcur on|off [FOLDER] create/remove TESTCUR.TXT (test driving: the cursor position the
                                       game polls follows the mouse messages, see hook.c; --restore
                                       removes it)
  install.py --testduel on|off [FOLDER] create/remove TESTDUEL.TXT (test only: Duel always offered and
                                       accepted in battle, see hook.c test_patch; --restore removes it)

Never run while the game is running. Steam's "Verify integrity of game files" also restores."""
import hashlib, os, shutil, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import launcher, paths  # noqa: E402

ORIG_DLL_SHA1 = '2166b81b279eac5d9e99f960a9850a6cf8f75e94'


def sha1(p):
    return hashlib.sha1(open(p, 'rb').read()).hexdigest()


def names(folder):
    return {f.lower(): f for f in os.listdir(folder)}


def install(steam):
    have = names(steam)
    dll = os.path.join(steam, have.get('koeicda.dll', 'koeicda.dll'))
    kept = os.path.join(steam, 'koeicda_orig.dll')
    if not os.path.exists(kept):
        if sha1(dll) != ORIG_DLL_SHA1:
            sys.exit('%s is not Koei\'s original and koeicda_orig.dll is missing: verify the game files in Steam' % dll)
        shutil.copyfile(dll, kept)
    shutil.copyfile(os.path.join(paths.BUILD, 'KOEICDA.DLL'), dll)
    print('installed koeicda.dll (original kept as koeicda_orig.dll)')
    shutil.copyfile(os.path.join(paths.BUILD, 'SAN8EN.PAK'), os.path.join(steam, 'SAN8EN.PAK'))
    shutil.rmtree(os.path.join(steam, 'english'), ignore_errors=True)
    exe = open(paths.orig('San8WPK_Launcher.exe'), 'rb').read()      # the launcher's English resource DLL: the same
    with open(os.path.join(steam, 'San8WPK_LauncherLOC.dll'), 'wb') as f:   # bytes our DLL writes at game start
        f.write(launcher.build(exe, launcher.load_tl(os.path.join(paths.TL, 'launcher.tsv'))))
    print('installed San8WPK_LauncherLOC.dll')
    print('installed SAN8EN.PAK')


def restore(steam):
    have = names(steam)
    for f in sorted(os.listdir(paths.ORIG)):
        p = os.path.join(steam, have.get(f.lower(), f))
        if not os.path.exists(p) or sha1(p) != sha1(os.path.join(paths.ORIG, f)):
            shutil.copyfile(os.path.join(paths.ORIG, f), p)
            print('restored', os.path.basename(p))
    kept = os.path.join(steam, 'koeicda_orig.dll')
    for f in (kept, os.path.join(steam, 'SAN8EN.PAK'), os.path.join(steam, 'TESTCUR.TXT'), os.path.join(steam, 'TESTDUEL.TXT'),
              os.path.join(steam, 'San8WPK_LauncherLOC.dll'),
              os.path.join(steam, 'TEXTLST.TXT')):
        if os.path.exists(f):
            os.remove(f)
    shutil.rmtree(os.path.join(steam, 'english'), ignore_errors=True)


def main(argv):
    if argv[:1] == ['--restore']:
        return restore(argv[1] if len(argv) > 1 else paths.STEAM_DEFAULT)
    if argv[:1] in (['--log'], ['--testcur'], ['--testduel']):
        p = os.path.join(argv[2] if len(argv) > 2 else paths.STEAM_DEFAULT,
                         {'--log': 'TEXTLOG.TXT', '--testcur': 'TESTCUR.TXT', '--testduel': 'TESTDUEL.TXT'}[argv[0]])
        if argv[1] == 'on':
            open(p, 'ab').close()
        elif os.path.exists(p):
            os.remove(p)
        return print(p, argv[1])
    install(argv[0] if argv else paths.STEAM_DEFAULT)


if __name__ == '__main__':
    main(sys.argv[1:])
