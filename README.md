# Romance of the Three Kingdoms VIII with Power Up Kit (Steam) — English Translation

A fan translation of **三國志VIII威力加強版**, sold on Steam as *Romance of the Three Kingdoms VIII
with Power Up Kit* (Koei Tecmo), into English. *Sangokushi VIII* is the eighth *Romance of the
Three Kingdoms*: you play a single officer in 2nd–3rd century China — a ruler, a viceroy, a
prefect, a vassal or a free officer — sit in your lord's council, work in the cities, make sworn
brothers and rivals, and lead your units in battle. The Steam release is the Traditional Chinese
PC version with the Power Up Kit; it has no English option.

> **This is a full machine translation.** All of the game's text was translated from
> Chinese by an AI model, not by a human translator, and it has not been proofread by a
> fluent Chinese speaker. Expect occasional mistranslations, awkward phrasing and
> inconsistent terms. Corrections are welcome. Officer names, places and game terms follow
> Koei's English releases of the series where they exist; none of Koei's English text is used.

> **This is a beta.** All of the game's text is in English and the main screens have been
> played, but not every event, battle screen and dialog has been seen in game yet. Expect
> some text that is squeezed, cut short or wrapped oddly.

This repository contains the English text and the tools that build the patch. It does **not**
contain the game or any of its data — you need the game on Steam.

## Screenshots

| | | |
|:-:|:-:|:-:|
| ![Launcher](docs/screenshots/01_launcher.png) | ![Title](docs/screenshots/02_title.png) | ![Start menu](docs/screenshots/03_start_menu.png) |
| Launcher | Title | Start menu |
| ![Scenario select](docs/screenshots/04_scenario.png) | ![Officer select](docs/screenshots/05_officers.png) | ![Game settings](docs/screenshots/06_settings.png) |
| Scenario select | Officer select | Game settings |
| ![Strategy screen](docs/screenshots/07_strategy.png) | ![Council speech](docs/screenshots/08_speech.png) | ![March command](docs/screenshots/09_march.png) |
| Strategy screen | Council speech | March command |
| ![City view](docs/screenshots/10_city.png) | ![War council](docs/screenshots/11_war_council.png) | ![Battle](docs/screenshots/12_battle.png) |
| City view | War council | Battle |

## What's translated

- All of the game's message text: officer dialogue, council and reports, events, battle and duel
  lines, the Power Up Kit's additions, the in-game guide and help pages
- Officer biographies and item descriptions
- Menus, lists, dialogs and system messages (the game program's strings and dialog resources)
- Officer, city and place names (modern pinyin: Luoyang, Chang'an), titles, ranks, items and
  scenario titles
- Graphics: start menu and Power Up Kit menu, scenario list, settings, officer creation and the
  editors, the strategy screen (command buttons, panels, info windows, date tiles), the city view
  (building signs, command buttons and windows), war council, battle and duel screens, save and
  load screens — redrawn at build time with an English font
- Steam's launcher window (buttons, title, messages)
- Names you give (a newborn child, new officers in the Power Up Kit editors) are typed in
  **pinyin**, e.g. family name `Zhuge`, given name `Kongming`, style `Zilong` (at most 2 syllables
  per box, the game's own limit). The game stores them as Chinese characters, so saves stay normal;
  they are shown in English everywhere. Click (or Tab) from one name box to the next.
- English text drawn in Arial with proportional spacing and word wrap; long names are condensed
  to fit their boxes
- **The opening movie is turned off**; the ending movie can be skipped with a left click, Esc,
  Space or Enter

Koei's title logo is left as it is. Long labels are abbreviated where the game's boxes are too
small.

## How it works

The patch is two files that go into the game folder:

- `koeicda.dll` — replaces Koei's small CD-audio DLL (which is kept as `koeicda_orig.dll`
  and still used). The game loads it at start; it lays out and word-wraps English text as the
  game draws it, applies the English program strings, dialogs and layout changes in memory, turns
  off the opening movie and makes the ending skippable. **San8WPK.exe is never changed** — not on
  disk, and its copy protection is left alone.
- `SAN8EN.PAK` — the changes to the game's data files (messages, names, graphics) as
  differences against the Steam files. On the first start the DLL checks the original files
  and writes the English copies into a folder `english\`; the game's own files stay untouched.
  It also writes `San8WPK_LauncherLOC.dll`, a resource file with the launcher's English buttons
  and texts that the launcher (a separate program) picks up by itself at its next start.

## Installing (players)

Download the release zip (`Sangokushi_8_PUK_Steam_English_v<version>.zip`) from the Releases
page. It contains `koeicda.dll`, `SAN8EN.PAK` and a README.txt. Works on Windows and on
Linux / Steam Deck with Proton.

1. In Steam: right-click the game > Manage > Browse local files. This opens the game folder
   (the one with `San8WPK.exe` and `koeicda.dll`).
2. Rename the game's `koeicda.dll` to `koeicda_orig.dll` (keep it).
3. Copy `koeicda.dll` and `SAN8EN.PAK` from the zip into the game folder.
4. Start the game from Steam as usual.

If the game still shows Chinese text, your game files differ from the version the patch was
made for: run Steam's "Verify integrity of game files", then do steps 2 and 3 again.

To uninstall: delete `koeicda.dll`, `SAN8EN.PAK`, `San8WPK_LauncherLOC.dll` and the `english`
folder, and rename `koeicda_orig.dll` back to `koeicda.dll`.

### Linux and Steam Deck (Proton)

The patch works under Proton as it is: no launch option is needed.

**Sharper picture with gamescope (recommended on a desktop).** The game draws a 1024x768
window, which Proton's default scaling blurs.
[gamescope](https://github.com/ValveSoftware/gamescope) can scale it up by whole pixels,
fullscreen. In Steam: right-click the game > Properties > General > **Launch Options**:

```
gamescope -w 1024 -h 768 -W 5120 -H 2160 -f -S integer -- %command%
```

- `-W` / `-H` = your screen's resolution (e.g. `-W 1920 -H 1080`, `-W 2560 -H 1440`,
  `-W 3840 -H 2160`).
- `-w 1024 -h 768` = the game's size.
- `-S integer` keeps the pixels square and sharp.

On a Steam Deck in Game Mode, gamescope already runs: no launch option is needed.

**Turn on Wine's virtual desktop (needed with gamescope, and for Full Screen).** VIII opens its
command windows (Talk, Gift, the officer picker, ...) as separate windows. Gamescope shows only the
focused window, so each one fills the whole screen with the main game hidden. In Proton's
stretched Full Screen mode, the buttons in those windows (e.g. **Target** in Talk / Gift) don't
react to clicks. A 1024x768 virtual desktop keeps all windows in one picture and fixes both. With
[protontricks](https://github.com/Matoking/protontricks):

```
protontricks 628040 vd=1024x768
```

(or `protontricks 628040 winecfg` > Graphics > *Emulate a virtual desktop*, 1024 x 768). Undo with
`protontricks 628040 vd=off`. Without gamescope, Window mode works without this setting.

## Building from source

Requirements: Python 3.10+, clang, lld-link and llvm-dlltool (LLVM, for the DLL), the Noto Serif
and Noto Sans fonts (Bold, all widths; in `/usr/share/fonts/noto/`), and the game installed by
Steam.

```
python -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python tools/setup.py [STEAM_FOLDER]   # checks the Steam files, copies them to orig/
.venv/bin/python tools/build.py                  # build/KOEICDA.DLL + build/SAN8EN.PAK
.venv/bin/python tools/install.py                # optional: install into the Steam folder (testing)
.venv/bin/python tools/install.py --restore      #           and put the original files back
.venv/bin/python tools/package.py <version>      # release/Sangokushi_8_PUK_Steam_English_v<version>.zip
```

`tools/setup.py` checks every game file against `tools/steam_files.tsv` (size and SHA-1).
`orig/`, `build/` and `release/` are never committed.

## Repository layout

| Path | Contents |
|---|---|
| `tl/msg/` | English for the message file `m_msg.s8` (one file per block), by block, message and segment |
| `tl/exestr.txt`, `tl/exestr_refs.tsv` | English for the strings in San8WPK.exe, by address; the program's references to them |
| `tl/dialogs.txt` | English for the program's dialog and menu resources |
| `tl/names/` | Officers, places, titles, items, forces and scenario titles |
| `tl/gfx.txt`, `tl/gfx_paste.tsv` | Text drawn into graphics; button tiles baked into the setup screens |
| `tools/setup.py`, `build.py`, `install.py`, `package.py` | Set up from the Steam folder, build, test-install, package |
| `tools/tl.py`, `s8msg.py`, `helpmap.py` | Translation files: check, stats, rebuild the compiled message script and its help pages |
| `tools/names.py`, `s8scen.py` | Name tables of the scenario data -> the DLL's name dictionary |
| `tools/exestr.py`, `exepatch.py`, `patchgen.py`, `dlg.py` | Program strings, layout changes and dialog resources -> runtime patches in the DLL |
| `tools/s8img.py`, `s8gfx.py`, `gfxmatch.py`, `imgops.py` | Game graphics: read, redraw with English |
| `tools/launcher.py`, `tl/launcher.tsv` | Steam's launcher window: English resource DLL (buttons redrawn, texts) |
| `tools/s8pak.py` | Data file differences -> `SAN8EN.PAK` |
| `hook/` | The DLL: message text layout (`msgtext.c`), text hooks and word wrap (`hook.c`), name sprites (`sprite.c`), dialog resources (`dialogs.c`), runtime program patches (`exepatch.c`), English data files (`datafiles.c`), no opening movie, skippable ending (`movie.c`) |

## Known issues

- Steam's launcher window turns English from the second start on (the patch writes the launcher's
  English resources the first time the game itself runs): on the very first start the top button
  (開始遊戲) starts the game.
- Some labels are squeezed to fit narrow boxes, and many are abbreviated. One-letter marks:
  C / A / M / R = commander / adviser / regular unit / reinforcements in battle lists; AP = action
  points, SP = strategy points, G = gold, P = privilege beside the portrait; B / A and H / F =
  Beginner / Advanced and Historical / Fictional on the save slots.
- Tested under Proton on Linux. On Windows only player reports so far (v0.9.2 fixes the Game Guide
  hanging on Windows with a non-Chinese system locale).
- v0.9.6 and v0.9.7 fix Yes/No questions that answered "No" by themselves (work proposals, banquet
  invitations, recruiting offers, prefect requests; in v0.9.7 visitors, requests from officers for the
  ruler's approval as in two-player games, marriage and a few event questions): the English text had
  fewer lines than the game waits for before it shows the buttons. v0.9.8 shortens about 140 questions
  whose last words could be cut off by long names (seen with the visit question in a two-player game).
  v0.9.9 fixes ten choice menus whose options were shifted by one line (council votes asked of the
  ruler's adviser: Approve / Oppose, Accept / Refuse / No advice; serving at the palace at the end of a
  month; a city uproar).
- Disasters and bandit raids at the start of a season go straight on to the council without showing the
  cities: the original game does the same.
- v0.9.10 fixes a crash at the start of the work council when a city has all four works (Cultivate,
  Commerce, Tech, Fortify) as its priorities: the English list overran a small buffer.
- v0.9.5 fixes a crash right after a failed tactic (Surprise, Spear Wall, Fire Arrow, Arrow Storm,
  Rockfall, Witchcraft) against a confused unit: the English name overran a small buffer when the enemy
  commented on the failure. v0.9.4 fixed a crash on Windows after some turns of a battle (the patch
  leaked fonts until Windows refused to make more). v0.9.3 fixed two other crashes (an officer popup
  caption with long ruler names, and the demand list in diplomacy).
- If the game still closes by itself, please send the file **S8CRASH.TXT** from the game folder
  (written only when the game crashes) together with what was on screen.

Bug reports with a screenshot and where it happened are welcome.

## Credits

- Translation and hacking: [damon-daemon](https://github.com/damon-daemon)
- Romance of the Three Kingdoms VIII with Power Up Kit © Koei Tecmo. This is an unofficial fan
  project, not affiliated with or endorsed by Koei Tecmo. Please support the official releases.

## License

The tools, documentation and English translation text in this repository are released under the
[MIT License](LICENSE). This covers only original work in this repository: the game itself and
all of its content (code, Chinese text, graphics, audio) are copyright Koei Tecmo and are not
included or licensed here.
