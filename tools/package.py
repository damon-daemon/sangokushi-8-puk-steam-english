"""Package a release: release/<Name>_v<version>.zip with koeicda.dll, SAN8EN.PAK and README.txt.

usage: .venv/bin/python tools/package.py 0.9.0

Run tools/build.py first. README.txt is generated from README.md (the notice, the "What's
translated", "Known issues" and "Credits" sections, where present) plus install instructions.
No Koei files are packaged: the DLL is our own code, SAN8EN.PAK holds diffs against the Steam data
files (applied by the DLL in the player's game folder, after checking the originals)."""
import os, re, sys, textwrap, zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths, s8pak  # noqa: E402

TITLE = 'Romance of the Three Kingdoms VIII with Power Up Kit (Steam) - English Translation'
ZIP_NAME = 'Sangokushi_8_PUK_Steam_English'

INSTALL = r"""For the Steam release "Romance of the Three Kingdoms VIII with Power Up Kit"
(Traditional Chinese, app 628040). Windows, or Linux / Steam Deck with Proton.

1. In Steam: right-click the game > Manage > Browse local files. This opens the
   game folder (the one with San8WPK.exe and koeicda.dll).
2. Rename the game's koeicda.dll to koeicda_orig.dll (keep it: the patch's DLL
   passes the game's audio calls on to it).
3. Copy koeicda.dll and SAN8EN.PAK from this zip into the game folder.
4. Start the game from Steam as usual. On the first start the patch writes the
   translated data files into a new folder "english" inside the game folder;
   the game's own files and San8WPK.exe are not changed. Steam's launcher
   window (the one with the start button) is English from the second start on.

If the game still shows Chinese text, the game files differ from the version
the patch was made for: run Steam's "Verify integrity of game files", then do
step 2 and 3 again (Steam puts the original koeicda.dll back).

To uninstall: delete koeicda.dll, SAN8EN.PAK, San8WPK_LauncherLOC.dll and the
"english" folder, and rename koeicda_orig.dll back to koeicda.dll (or delete
it too and let Steam's "Verify integrity of game files" restore the original).

Linux (Proton): no launch option is needed. For a sharper fullscreen picture
use gamescope with integer scaling: Steam > right-click the game > Properties >
General > Launch Options:
  gamescope -w 1024 -h 768 -W 5120 -H 2160 -f -S integer -- %command%
(-W/-H = your screen's resolution, e.g. -W 1920 -H 1080.) On a Steam Deck in
Game Mode gamescope already runs: nothing to set."""


def section(md, name):
    m = re.search(r'^## %s\n(.*?)(?=^## |\Z)' % re.escape(name), md, re.S | re.M)
    return m.group(1).strip() if m else ''


def plain(text):
    """Markdown -> readable plain text (bold, code, links, quotes)."""
    text = re.sub(r'\*\*(.+?)\*\*', r'\1', text)
    text = re.sub(r'(?<!\w)\*(.+?)\*(?!\w)', r'\1', text)
    text = re.sub(r'`([^`]*)`', r'\1', text)
    text = re.sub(r'\[([^\]]+)\]\(([^)]+)\)', r'\1 (\2)', text)
    return re.sub(r'^> ?', '', text, flags=re.M)


def heading(t):
    return '%s\n%s\n' % (t, '-' * len(t))


def main():
    if len(sys.argv) != 2:
        sys.exit('usage: tools/package.py VERSION   (e.g. 0.9.0)')
    version = sys.argv[1]
    dll = os.path.join(paths.BUILD, 'KOEICDA.DLL')
    pak = os.path.join(paths.BUILD, 'SAN8EN.PAK')
    for p in (dll, pak):
        if not os.path.exists(p):
            sys.exit('missing %s (run tools/build.py first)' % p)
    for nm, osz, ocrc, nsz, ncrc, ops in s8pak.read(pak):          # pack made against these orig/ files
        old = open(paths.orig(s8pak.source(nm)), 'rb').read()
        if len(old) != osz or s8pak.crc(old) != ocrc:
            sys.exit('SAN8EN.PAK entry %s does not match orig/ (rebuild)' % nm)
    rp = os.path.join(paths.ROOT, 'README.md')
    md = open(rp, encoding='utf-8').read() if os.path.exists(rp) else ''

    out = [TITLE, 'Version %s' % version, '=' * len(TITLE), '']
    for pat in (r'^> \*\*This is a full machine translation.*?(?=\n\n|\Z)', r'^> \*\*This is a beta.*?(?=\n\n|\Z)'):
        m = re.search(pat, md, re.S | re.M)
        if m:
            out += [textwrap.fill(' '.join(plain(m.group(0)).split()), 78), '']
    for name in ("What's translated",):
        if section(md, name):
            out += [heading(name), plain(section(md, name)), '']
    out += [heading('How to install'), INSTALL, '']
    for name in ('Known issues', 'Credits'):
        if section(md, name):
            out += [heading(name), plain(section(md, name)), '']
    readme = '\n'.join(out).replace('\n\n\n', '\n\n')

    os.makedirs(os.path.join(paths.ROOT, 'release'), exist_ok=True)
    zpath = os.path.join(paths.ROOT, 'release', '%s_v%s.zip' % (ZIP_NAME, version))
    with zipfile.ZipFile(zpath, 'w', zipfile.ZIP_DEFLATED) as z:
        z.write(dll, 'koeicda.dll')
        z.write(pak, 'SAN8EN.PAK')
        z.writestr('README.txt', readme.replace('\n', '\r\n'))
    print('%s (koeicda.dll, SAN8EN.PAK, README.txt)' % zpath)


if __name__ == '__main__':
    main()
