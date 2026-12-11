"""Check the Steam install and copy its clean files into orig/ (git-ignored, never distributed).

Reads Romance of the Three Kingdoms VIII with Power Up Kit as installed by Steam (folder San8WPK),
checks every file listed in tools/steam_files.tsv (size + SHA-1), and copies them to orig/ with
upper-case names (m_msg.s8 -> orig/M_MSG.S8, San8WPK.exe -> orig/SAN8WPK.EXE): the *.s8 data, DLLs, the gaiji font
the EXE and Steam's launcher
(tools/launcher.py reads its resources). Music/sound/movies, saves and help files are not needed. Run once after cloning.

usage: python3 tools/setup.py [STEAM_FOLDER]
       (default ~/.local/share/Steam/steamapps/common/San8WPK)
       python3 tools/setup.py --manifest [STEAM_FOLDER]   (maintainer: rewrite steam_files.tsv)"""
import hashlib, os, shutil, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths  # noqa: E402

MANIFEST = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'steam_files.tsv')


def sha1(path):
    h = hashlib.sha1()
    with open(path, 'rb') as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def wanted(name):
    n = name.lower()
    return ((n.endswith('.s8') and not n.startswith('d_save')) or n.endswith('.dll') or n.endswith('.tte')
            or n in ('san8wpk.exe', 'san8wpk_launcher.exe'))


def write_manifest(steam):
    rows = []
    for f in sorted(os.listdir(steam), key=str.lower):
        p = os.path.join(steam, f)
        if os.path.isfile(p) and wanted(f):
            rows.append('%s\t%d\t%s\n' % (f, os.path.getsize(p), sha1(p)))
    with open(MANIFEST, 'w') as out:
        out.write('# Steam San8WPK files read by the tools: name<TAB>size<TAB>SHA-1 (tools/setup.py --manifest)\n')
        out.writelines(rows)
    print('%s: %d files' % (MANIFEST, len(rows)))


def main(argv):
    if argv[:1] == ['--manifest']:
        return write_manifest(argv[1] if len(argv) > 1 else paths.STEAM_DEFAULT)
    steam = argv[0] if argv else paths.STEAM_DEFAULT
    if not os.path.isdir(steam):
        sys.exit('%s: not found. Give the San8WPK folder (Steam: Manage > Browse local files).' % steam)
    have = {f.lower(): f for f in os.listdir(steam)}
    rows = [l.rstrip('\n').split('\t') for l in open(MANIFEST) if not l.startswith('#')]
    bad = []
    os.makedirs(paths.ORIG, exist_ok=True)
    for name, size, digest in rows:
        src = have.get(name.lower())
        if src is None:
            bad.append('%s: missing' % name)
            continue
        p = os.path.join(steam, src)
        if os.path.getsize(p) != int(size) or sha1(p) != digest:
            bad.append('%s: changed (size %d, SHA-1 %s; expected %s %s)' % (src, os.path.getsize(p), sha1(p), size, digest))
            continue
        dst = os.path.join(paths.ORIG, name.upper())
        if not (os.path.exists(dst) and sha1(dst) == digest):
            shutil.copyfile(p, dst)
    if bad:
        sys.exit('These files do not match the Steam release the patch is made for '
                 '(Steam: Properties > Installed Files > Verify integrity):\n  ' + '\n  '.join(bad))
    print('orig/: %d clean files checked and copied' % len(rows))


if __name__ == '__main__':
    main(sys.argv[1:])
