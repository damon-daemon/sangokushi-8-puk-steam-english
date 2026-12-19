"""Message translation (M_MSG.S8): show the Chinese, apply English batches, check, build.

Unit = one block of M_MSG.S8 (1..323; block 1 = grammar entries: pronouns and forms of address
that the codes {0554}+n print). The translated unit is the **segment**: a run of text, line breaks
and inline codes between two structure codes (tools/s8msg.py Block.parts). Key `@B.M.K` = block,
message, segment index. English lives in tl/msg/BBB.txt (committed: English only):
    @73.0.1
    English text on one line
    (blank line)
A segment without a record keeps its Chinese, unless a segment with the same Chinese anywhere has
English (translation memory; block 1 excluded; hidden from `show --todo`). A record with an empty
line = no text at all (a fragment whose meaning the neighbours already carry).

Notation of a record: ASCII text; inline codes copied from the Chinese ({00ce:"N"} {0558}
{01d7:00000000}: they print a name / number / form of address); `{R}` = a wanted line break;
`{P}` = paragraph break with an empty line (narration); `{s}` = a space at the very start or end
of the record (plain spaces there are trimmed). The line breaks at the start and end of the
Chinese segment are kept by the tool: don't write them. Chinese `{R}` inside a sentence is only
the Chinese wrap: leave it out (the game word-wraps English).

Checks (apply, check): ASCII only, no `$`, no `@R`; only inline codes, each kind of the original
present and not more often than there (codes of PRONOUN / ADDRESS entries may be left out);
narration pages (text placed by {051f:x y}: no page break in the game) must fit: lines at the
column width <= Chinese lines + 4 and the frame; BOXES (fixed DrawTextA boxes such as the
scenario descriptions, the biography and item statics) likewise. Layouts measured in the game
(phase 3, session 2): PANELS (49, 281: the tool word-wraps the English into lines), the in-game help
(57-64, 68-72, tools/helpmap.py: pages wrapped by the tool with hanging indents, link lines fixed by
position, titles centred, helper speech in a box) and the term dictionary (65 lists: one link per
line; 66 / 67 popups: free). Records of blocks 57-72 may use the help markup HELP_SYMS (full-width
space, bullets, arrows, colour letters ａｂｃｄ).

usage: tl.py show B [M [N]] [--todo]   segments of block B (messages M..N) with structure hints
       tl.py apply B FILE              merge a batch file (same format) into tl/; nothing is
                                       written while an error remains
       tl.py check [B...]              check the tl/ files
       tl.py stats [B...]              translated / by memory / todo per block (segments, chars)
       tl.py build                     -> build/data/M_MSG.S8"""
import collections, functools, itertools, os, re, shutil, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import helpmap, paths, s8msg  # noqa: E402

GRAMMAR = 1                     # block of the {0554}+n entries
# grammar entries that are pronouns (I 4 5, we 6, you 9 10, he/she 14) or address the listener
# (7 8 11 12: name / Father / Brother / Your Majesty): English may write the pronoun instead
PRONOUN = {4, 5, 6, 9, 10, 14}
ADDRESS = {7, 8, 11, 12}
OPTIONAL = {0x554 + n for n in PRONOUN | ADDRESS}
FONT = '/usr/share/fonts/liberation/LiberationSans-Bold.ttf'   # = Arial bold metrics
FONT_PX = 24                    # the game's message font: lfHeight -24, bold
LINE_H, FRAME_BOTTOM = 26, 690  # narration line height, lowest text line bottom (1024x768)
NARR_SHIFT = 88                 # hook/msgtext.c: the narration column is widened by this per side
STR_MAX = 0x400                 # one string: the game copies at most 0x4af bytes (0x421d20)
FONT_REG = '/usr/share/fonts/liberation/LiberationSans-Regular.ttf'
# fixed boxes drawn with DrawTextA (no paging): (block, first message, last message) ->
# (width px, max lines, font px). 48.2-57 scenario descriptions (hook WRAP_PX 384, font -16),
# 48.60-115 scenario titles in the list (rect 184x24, the hook makes the font 10 px: measured at 12 for margin)
BOXES = {(48, 2, 57): (384, 7, 16), (48, 60, 115): (184, 2, 12),
         # statics (user32 word wrap; hook.c shrinks the font down to 75 % to fit: measured at 13 px,
         # ~15 px a line): item description 161x64, officer biographies 290x64 (fonts -16), made 76 / 78
         # px tall by hook.c (GROW): 5 lines
         (52, 0, 999): (161, 5, 13), (53, 0, 999): (290, 5, 13), (54, 0, 999): (290, 5, 13),
         (55, 0, 999): (290, 5, 13), (56, 0, 999): (290, 5, 13),
         # PUK campaign stage titles: DrawTextA rect 162x34, font -16 with lfWidth 8 (measured in game:
         # measures like Liberation Sans 15)
         (282, 0, 999): (162, 2, 15)}
# line panels (0x45d25a: the message is split at its breaks, each line one DrawTextA of one line): the
# tool word-wraps the English into lines at build time. 49.0-11 recommended-scenario descriptions
# (two columns of 5 lines, 320 px), 281 PUK campaign stage overviews (304 px, 10 lines with the
# turn-limit line). (block, first, last) -> (width px, max lines, font px)
PANELS = {(49, 0, 11): (320, 10, 16), (281, 0, 999): (304, 10, 16)}
# in-game help (tools/helpmap.py): pages = lines of TextOutA (Arial 16 regular), one line window
# each (width = bytes * 8), 12 lines; the tool wraps long lines (hanging indent, colour letter
# carried over) and pads lines with spaces when the text is wider than bytes * 8. Link lines are
# fixed by position: lines up to the last link must stay one line each.
HELP_PX, HELP_LINES, HELP_TITLE_PX, HELPER_BOX = 470, 12, 224, (320, 4, 16)
HELP_BLOCKS = set(range(57, 73))
DICT_LISTS, DICT_POPUPS = 65, (66, 67)      # term dictionary: lists (one link per line) / popups
# characters of the help markup that English records in HELP_BLOCKS may use: full-width space
# (indent), bullets, arrows (raise / lower), colour letters (a yellow heading, b orange, c toggles,
# d back to normal)
HELP_SYMS = '　●◆◇■★‧↑↓→ａｂｃｄ'
BULLETS = '●◆◇■★‧↑↓→'
COLOURS = 'ａｂｃｄ'
PARA = '{R}　　{R}'     # Chinese notation of an empty line between narration paragraphs
# yes/no prompts: a message that starts with the window code {000e} / {000f} / {0010} shows the Yes / No
# buttons once the script has passed 1 / 2 / 3 line breaks (the Chinese always has exactly that many;
# with fewer the game never waits and counts the prompt as No in the council and city phases -- player
# report, phase 5 session 7). The tool lays the English out with as many {R} (box 480 px, message font;
# the game wraps a longer line itself, the page holds 3 lines).
PROMPT_CODES = {0x0e: 1, 0x0f: 2, 0x10: 3}
PROMPT_PX = 316                 # council / city prompts: speech window layout (LINE_W 336) minus NAME_RESV 20 (msgtext.c keeps it free at a string end)
PROMPT_BRANCH = (0x34, 0x35)   # elif / else: the next branch's text is the same prompt
WINDOW_OPS = range(0x03, 0x11)  # line-collecting windows (see window_op)
MENU_OPS = range(0x03, 0x0e)    # choice menus: question lines + options, {R} count must match
# prompts with 4+ names (two on one line): measured with ~85th-percentile officer names (125 px) instead of
# the prompt stand-in (PROMPT_NAME, 172 px): two names + 94 px per line; applies to every segment with the same Chinese
PROMPT_LOOSE = {(7, 84, 0), (7, 104, 0), (23, 1, 4), (23, 1, 5)}
PROMPT_SHOWN = 3                # the prompt's page holds 3 lines (102 px, lines of 34)
KEY = re.compile(r'@(\d+)\.(pre|\d+)\.(\d+)')
HINT = {0x35: 'else', 0x36: 'endif', 0x38: 'or', 0x39: 'end-random', 0x1f: 'wait', 0x21: 'page',
        0x22: 'end', 0x1e: 'return', 0x3b: 'return', 0x3c: 'end'}


@functools.lru_cache(None)
def msgfile():
    return s8msg.load()


def path(b):
    return os.path.join(paths.TL, 'msg', '%03d.txt' % b)


def mkey(m):
    return -1 if m == 'pre' else m


def split_r(s):
    """notation -> (leading {R}s, core, trailing {R}s); rows of only full-width spaces count as breaks"""
    a = re.match(r'(\u3000*\{R\})*', s).group(0)        # also padding rows of full-width spaces
    z = re.search(r'(\{R\}\u3000*)*$', s[len(a):]).group(0)
    return a, s[len(a):len(s) - len(z)], z


class Seg:
    """One segment of the original: key, tokens, Chinese core notation, narration position."""
    def __init__(self, key, toks, narr, before):
        self.key, self.toks, self.narr, self.before = key, toks, narr, before
        self.lead, self.zh, self.trail = split_r(s8msg.notation(toks))
        self.text = any(t.kind == 'S' for t in toks)


@functools.lru_cache(None)
def segments(b):
    """-> {(b, m, k): Seg} in order (every segment, with or without text)."""
    blk = msgfile().blocks[b]
    out = {}
    for name, a, e in blk.ranges():
        k, narr, before = 0, None, []
        for kind, x in blk.parts(a, e):
            if kind == 'code':
                if x.kind == 0x51f:
                    narr = (int.from_bytes(x.raw[3:7], 'little'), int.from_bytes(x.raw[7:11], 'little'))
                elif x.kind == 0x522:
                    narr = None
                before.append(x)
            else:
                out[b, name, k] = Seg((b, name, k), x, narr, before)
                k, before = k + 1, []
    return out


def blocks():
    return [b for b in msgfile().order if msgfile().blocks[b].tab is not None]


# ---- tl files
def parse(p):
    """batch/tl file -> {(b, m, k): text} (keeps order)"""
    out, key = {}, None
    for n, ln in enumerate(open(p, encoding='utf-8'), 1):
        ln = ln.rstrip('\n')
        mm = KEY.fullmatch(ln.strip())
        if mm:
            m = mm.group(2)
            key = (int(mm.group(1)), m if m == 'pre' else int(m), int(mm.group(3)))
            if key in out:
                raise ValueError('%s:%d: %s twice' % (p, n, ln.strip()))
            out[key] = None
        elif key is not None and out[key] is None:
            out[key] = ln.strip(' \t\r')   # not str.strip(): full-width space indents (help) are text
        elif ln.startswith('#') or not ln.strip():
            continue
        else:
            raise ValueError('%s:%d: unexpected line (one line per record): %r' % (p, n, ln[:50]))
    for k, t in out.items():
        if t is None:
            out[k] = ''
    return out


@functools.lru_cache(None)
def read(b):
    return parse(path(b)) if os.path.exists(path(b)) else {}


def write(b, recs):
    os.makedirs(os.path.dirname(path(b)), exist_ok=True)
    with open(path(b), 'w', encoding='utf-8') as f:
        for k in sorted(recs, key=lambda k: (mkey(k[1]), k[2])):
            f.write('@%d.%s.%d\n%s\n\n' % (k[0], k[1], k[2], recs[k]))
    read.cache_clear()
    memory.cache_clear()


@functools.lru_cache(None)
def memory():
    """Chinese core notation -> English (first translation in block order wins)."""
    tm = {}
    for b in blocks():
        if b == GRAMMAR:
            continue
        segs = segments(b)
        for k, t in sorted(read(b).items(), key=lambda kv: (mkey(kv[0][1]), kv[0][2])):
            if k in segs and segs[k].text:
                tm.setdefault(segs[k].zh, t)
    return tm


def english(seg):
    """-> English record text for a segment or None."""
    b = seg.key[0]
    t = read(b).get(seg.key)
    if t is None and b != GRAMMAR and seg.text:
        t = memory().get(seg.zh)
    return t


# ---- checks
def expand(text):
    """record text -> notation (without the kept leading/trailing breaks)"""
    return text.replace('{s}', ' ').replace('{P}', PARA)


def codes(toks):
    return collections.Counter(t.raw for t in toks if isinstance(t.kind, int))


def code_name(raw):
    return s8msg.notation([s8msg.Tok(0, raw[1] | raw[2] << 8, raw)])


@functools.lru_cache(None)
def _font(path=FONT, size=FONT_PX):
    from PIL import ImageFont
    return ImageFont.truetype(path, size)


def in_table(table, key):
    b, m, _ = key
    for (bb, a, z), v in table.items():
        if bb == b and m != 'pre' and a <= m <= z:
            return v
    return None


@functools.lru_cache(None)
def help_roles():
    """(block, message) -> ('page', link line indices) / ('title', ()) / ('helper', ())"""
    r = {(b, m): ('page', links) for (b, m), (face, links, idx, cnt) in helpmap.PAGES.items()}
    for (b, m), (face, links, idx, cnt) in helpmap.PAGES.items():
        if idx == 0:
            r.setdefault((b, m - 2), ('title', ()))
            r.setdefault((b, m - 1), ('helper', ()))
    return r


def role(seg):
    """layout role of a segment: None (ordinary), 'page' / 'title' / 'helper' (help), 'list'
    (dictionary list), 'panel' (line panel)"""
    b, m, _ = seg.key
    if m == 'pre':
        return None
    if b == DICT_LISTS:
        return 'list' if '{R}' in seg.zh else 'title'
    if b in HELP_BLOCKS and b not in DICT_POPUPS:
        return help_roles().get((b, m), ('page', ()))[0]
    if in_table(PANELS, seg.key):
        return 'panel'
    return None


def links(seg):
    return help_roles().get(seg.key[:2], ('', ()))[1]


def box(seg):
    return in_table(BOXES, seg.key) or (HELPER_BOX if role(seg) == 'helper' else None)


def typical(s):
    """codes -> typical printed strings (for measuring)"""
    s = re.sub(r'\{0[01][0-9a-f]{2}:"[A-Z]*"\}', 'Gongsun Zan', s)
    s = re.sub(r'\{01d[78]:[0-9a-f]*\}', '99999', s)
    return re.sub(r'\{[0-9a-f]{4}[^}]*\}', 'Your Majesty', s)


def width(s, font):
    """px of one line of notation (full-width characters = font size, colour letters 0)"""
    w = 0
    for run in re.split(r'([^\x00-\x7f])', typical(s)):
        if len(run) == 1 and ord(run) > 0x7f:
            w += 0 if run in COLOURS else font.size
        elif run:
            w += font.getlength(run)
    return w


def colour_after(s, c=None):
    """active colour letter after line s (starting with c)"""
    for ch in s:
        if ch in 'ａｂ':
            c = ch
        elif ch == 'ｃ':
            c = None if c == 'ｃ' else 'ｃ'
        elif ch == 'ｄ':
            c = None
    return c


def wrap_line(line, px, font, indent=''):
    """greedy word wrap of one line -> lines (continuations start with indent)"""
    out, cur = [], ''
    for w in line.split(' '):
        t = (cur + ' ' + w) if cur else w
        if cur and cur != indent and width(t, font) > px:
            out.append(cur)
            cur = indent + w
        else:
            cur = t
    return out + [cur]


def wrap_help(text):
    """help page record -> lines: long lines wrapped at HELP_PX with a hanging indent (the line's
    own indent, one full-width space more after a bullet) and the colour letter carried over; empty
    lines become two full-width spaces (as in the Chinese); lines padded with spaces where the text is
    wider than the game's line window (bytes * 8)"""
    font = _font(FONT_REG, 16)
    out = []
    for line in text.split('{R}'):
        if not line.strip(' '):
            out.append('　　')
            continue
        if width(line, font) <= HELP_PX:
            parts = [line]
        else:
            mm = re.match(r'([ 　]*)([ａｂｃｄ]?)(.?)', line)
            indent = mm.group(1) + ('　' if mm.group(3) and mm.group(3) in BULLETS else '')
            parts, c = [], None
            for p in wrap_line(line, HELP_PX, font, indent):
                if parts and c:
                    p = p[:len(indent)] + c + p[len(indent):]
                c = colour_after(p, c)
                parts.append(p)
        out += [pad(p, font) for p in parts]
    return out


def pad(line, font):
    """help / dictionary line: trailing spaces until the game's line window (bytes * 8) is wide enough"""
    if not line.strip(' '):
        return '\u3000\u3000'
    while width(line, font) > 8 * len(line.encode('cp950')):
        line += ' '
    return line


def wrap_panel(text, px, font):
    out = []
    for para in text.split('{R}'):
        out += wrap_line(para, px, font)
    return out


def centre(text, px, font):
    pad = int((px - width(text, font)) / 2 / font.getlength(' '))
    return ' ' * max(pad, 0) + text


@functools.lru_cache(None)
def window_op(key):
    """window code (0x03-0x10) whose text segment key is, else None.
    The script ops 0x03-0x10 open a window whose text the game collects line by line ({R} = next field;
    0x419d10): Yes / No prompts 0x0e / 0x0f / 0x10 (1 / 2 / 3 lines) and choice menus 0x03-0x0d (a fixed
    number of question lines, then one option per line; 0x419750). The text is the first text segment
    after the code, or after an elif / else of an if-chain that starts right after the code (one branch
    per case: visit 8.0, spy 14.1, call-up 13.12). Later elif / else of the message don't count."""
    b, m, want = key
    blk = msgfile().blocks[b]
    for name, a, e in blk.ranges():
        if name != m:
            continue
        last = armed = None
        chain = False
        k = 0
        for kind, x in blk.parts(a, e):
            if kind == 'code':
                if x.kind in WINDOW_OPS:
                    last = armed = x.kind
                    chain = False
                elif 0x26 <= x.kind <= 0x33 and armed is not None:
                    chain = True
                elif x.kind in PROMPT_BRANCH and chain:
                    armed = last
                elif x.kind == 0x36:
                    chain = False
                continue
            if k == want:
                return armed
            if segments(b)[b, m, k].text:
                armed = None
            k += 1
    return None


@functools.lru_cache(None)
def prompt_lines(key):
    """lines (1-3) of the yes/no prompt that segment key is the text of, else None (help pages with one
    {000e} and a long text don't match: the Chinese must have exactly the code's number of lines)"""
    op = window_op(key)
    if op not in PROMPT_CODES:
        return None
    b, m, k = key
    blk = msgfile().blocks[b]
    toks = blk.segments()[m, k]
    return PROMPT_CODES[op] if [t.kind for t in toks].count('R') == PROMPT_CODES[op] else None


PROMPT_NAME = 'ChengIYuanzhi'   # officer names (codes 00d0-00ff) in prompts: measured as Cheng Yuanzhi (172 px,
                                # ~99th percentile), no break inside; places / forces keep the stand-in of typical()


def prompt_wide(s):
    return re.sub(r'\{00[d-f][0-9a-f]:"N"\}', PROMPT_NAME, s)


def prompt_px(key):
    """line width the prompt check / layout uses (PROMPT_LOOSE: also its memory copies, same Chinese)"""
    zh = {segments(k[0])[k].zh for k in PROMPT_LOOSE}
    return PROMPT_PX + (94 if segments(key[0])[key].zh in zh else 0)


def prompt_cuts(text, want, px=PROMPT_PX):
    """English body -> (lines on screen, notation with exactly want - 1 {R}): the English's own {R}
    kept, the other breaks between words; fewest lines on screen (the game wraps a line wider than
    the box), then breaks after punctuation, then even lines. Too few words: empty lines."""
    font = _font()
    words, forced = [], set()
    for i, para in enumerate(text.split('{R}')):
        if i:
            forced.add(len(words))
        words += para.split(' ')
    slots = [i for i in range(1, len(words)) if i not in forced]
    free = want - 1 - len(forced)
    if free < 0:
        return 99, text
    best = None
    for extra in itertools.combinations(slots, min(free, len(slots))):
        cuts = sorted(forced | set(extra))
        parts = [' '.join(words[x:y]) for x, y in zip([0] + cuts, cuts + [len(words)])]
        parts += [''] * (want - len(parts))
        shown = sum(len(wrap_line(prompt_wide(x), px, font)) for x in parts)
        ws = [width(prompt_wide(x), font) for x in parts]
        score = (shown, sum(0 if words[c - 1][-1:] in ',.;:!?' else 120 for c in extra) + max(ws) - min(ws))
        if best is None or score < best[0]:
            best = (score, parts)
    return best[0][0], '{R}'.join(best[1])


def layout(seg, text):
    """record text (expanded notation) -> notation as built (line breaks of help pages and panels,
    centred titles)"""
    r = role(seg)
    if not text.strip(' '):
        return text
    n = prompt_lines(seg.key)
    if n is not None:
        return prompt_cuts(text, seg.zh.count('{R}') + 1, prompt_px(seg.key))[1]
    if r == 'page':
        return '{R}'.join(wrap_help(text))
    if r == 'list':
        return '{R}'.join(pad(x, _font(FONT_REG, 16)) for x in text.split('{R}'))
    if r == 'panel':
        px, cap, size = in_table(PANELS, seg.key)
        return '{R}'.join(wrap_panel(text, px, _font(FONT_REG, size)))
    if r == 'title' and text:
        return centre(text, HELP_TITLE_PX, _font(FONT_REG, 16))
    return text


def lines(s, px, font=None):
    """wrapped line count of notation s (codes as typical strings) at px"""
    s = re.sub(r'\{0[01][0-9a-f]{2}:"[A-Z]*"\}', 'Gongsun Zan', s)
    s = re.sub(r'\{01d[78]:[0-9a-f]*\}', '99999', s)
    s = re.sub(r'\{[0-9a-f]{4}[^}]*\}', 'Your Majesty', s)
    n = 0
    for para in s.split('{R}'):
        n += 1
        cur = ''
        for w in para.split(' '):
            t = (cur + ' ' + w) if cur else w
            if cur and (font or _font()).getlength(t) > px:
                n += 1
                cur = w
            else:
                cur = t
    return n


def problems(seg, text):
    """-> (errors, warnings) of an English record for a segment"""
    errs, warn = [], []
    plain = re.sub(r'\{[^{}]*\}', '', text)
    extra = HELP_SYMS if seg.key[0] in HELP_BLOCKS else ''
    bad = sorted(set(ch for ch in text if not ' ' <= ch <= '~' and ch not in extra))
    if bad:
        return ['non-ASCII text %s (use ASCII quotes, ..., --)' % ' '.join(bad)], warn
    if '$' in plain or '@R' in plain or '{' in plain or '}' in plain:
        return ['"$", "@R" and stray braces cannot be used in text'], warn
    if text.startswith(('{R}', '{P}')) or text.endswith(('{R}', '{P}')):
        errs.append('no {R}/{P} at the start or end: the tool keeps the original breaks there')
    try:
        toks = s8msg.parse_notation(expand(text))
    except (s8msg.Bad, ValueError, UnicodeError) as x:
        return errs + ['bad notation: %s' % x], warn
    if any(t.kind == 'L' or (isinstance(t.kind, int) and not s8msg.inline(t.kind)) for t in toks):
        return errs + ['only inline codes of the Chinese segment may be used'], warn
    co, ce = codes(seg.toks), codes(toks)
    for raw, n in sorted(ce.items()):
        if raw not in co:
            errs.append('code %s is not in the Chinese segment' % code_name(raw))
        elif n > co[raw]:
            errs.append('code %s used %d times (Chinese: %d)' % (code_name(raw), n, co[raw]))
    for raw in sorted(co):
        op = raw[1] | raw[2] << 8
        if raw not in ce and op not in OPTIONAL:
            errs.append('code %s missing' % code_name(raw))
    if not seg.text and text:
        warn.append('segment has no Chinese text')
    if seg.narr and seg.text:
        x, y = seg.narr
        px = 1024 - 2 * (x - NARR_SHIFT) if 200 <= x <= 360 else 1024 - x - 24
        zl = seg.zh.count('{R}') + 1
        cap = min(max(zl, (FRAME_BOTTOM - y) // LINE_H), zl + 4)
        n = lines(expand(text), px)
        if n > cap:
            errs.append('narration: ~%d lines at %d px, max %d (no page break here): shorten' % (n, px, cap))
    bx = box(seg)
    if bx and seg.text:
        px, cap, size = bx
        n = lines(expand(text), px, _font(FONT_REG, size))
        if n > cap:
            errs.append('box: ~%d lines at %d px, max %d: shorten' % (n, px, cap))
    if seg.text and window_op(seg.key) in MENU_OPS and expand(text).count('{R}') != seg.zh.count('{R}'):
        errs.append('choice menu: %d {R} like the Chinese (question lines, then one option per line), not %d'
                    % (seg.zh.count('{R}'), expand(text).count('{R}')))
    if seg.text and prompt_lines(seg.key) is not None:
        want = seg.zh.count('{R}') + 1
        shown, _ = prompt_cuts(expand(text), want, prompt_px(seg.key))
        if shown > PROMPT_SHOWN:
            errs.append('yes/no prompt: ~%d lines on screen in %d text lines, max %d: shorten' % (shown, want, PROMPT_SHOWN))
    if seg.text:
        errs += layout_problems(seg, expand(text))
    return errs, warn


def layout_problems(seg, text):
    r, font = role(seg), _font(FONT_REG, 16)
    if r == 'page':
        out = wrap_help(text)
        if len(out) > HELP_LINES:
            return ['help page: %d lines after wrapping at %d px, max %d: shorten' % (len(out), HELP_PX, HELP_LINES)]
        lk = links(seg)
        if lk:
            own = text.split('{R}')
            if len(own) <= max(lk):
                return ['help page: link lines %s (0-based) must keep their place: write the page '
                        'line by line as the Chinese ({R} between lines)' % ','.join(map(str, lk))]
            long = [i for i in range(max(lk) + 1) if width(own[i], font) > HELP_PX]
            if long:
                return ['help page: line %s must stay one line (%d px max: links follow by position)'
                        % (','.join(map(str, long)), HELP_PX)]
    elif r == 'list':
        own, zh = text.split('{R}'), seg.zh.split('{R}')
        if len(own) != len(zh):
            return ['dictionary list: %d lines, the Chinese has %d (each line is a link)' % (len(own), len(zh))]
        long = [i for i, x in enumerate(own) if width(x, font) > HELP_PX]
        if long:
            return ['dictionary list: line %s wider than %d px' % (','.join(map(str, long)), HELP_PX)]
    elif r == 'title':
        if width(text, font) > HELP_TITLE_PX or '{R}' in text:
            return ['title: one line of at most %d px' % HELP_TITLE_PX]
    elif r == 'panel':
        px, cap, size = in_table(PANELS, seg.key)
        n = len(wrap_panel(text, px, _font(FONT_REG, size)))
        if n > cap:
            return ['panel: %d lines at %d px, max %d: shorten' % (n, px, cap)]
    return []


def skey(k):
    return '@%d.%s.%d' % k


def check(bs):
    bad = n = 0
    for b in bs:
        segs = segments(b)
        for k, t in read(b).items():
            n += 1
            e, w = problems(segs[k], t) if k in segs else (['no such segment'], [])
            for x in e + w:
                print('%s %s: %s' % ('ERR ' if x in e else 'warn', skey(k), x))
            bad += bool(e)
    print('%d records checked, %d with errors' % (n, bad))
    return bad


def apply(b, batch):
    new = parse(batch)
    segs = segments(b)
    nerr = 0
    for k, t in new.items():
        if k[0] != b or k not in segs:
            print('ERR  %s: no such segment in block %d' % (skey(k), b))
            nerr += 1
            continue
        e, w = problems(segs[k], t)
        for x in e + w:
            print('%s %s: %s' % ('ERR ' if x in e else 'warn', skey(k), x))
        nerr += len(e)
    if nerr:
        print('%d errors: nothing written' % nerr)
        return 1
    recs = dict(read(b))
    recs.update(new)
    write(b, recs)
    print('%s: %d records applied, %d in the file' % (path(b), len(new), len(recs)))
    return 0


# ---- show
@functools.lru_cache(None)
def names_dict():
    """Chinese name -> English, hints for translators: the VIII names table (tools/names.py,
    build/names.tsv), kind-N keys of 2+ characters."""
    import names
    d = {}
    for zh, (en, kind, src) in names.table().items():
        if kind == 'N' and len(zh) > 1:
            d[zh] = en
    return d


def find_names(s, out):
    d = names_dict()
    if not d:
        return
    lens = sorted({len(k) for k in d}, reverse=True)
    i = 0
    while i < len(s):
        for n in lens:
            if s[i:i + n] in d:
                out[s[i:i + n]] = d[s[i:i + n]]
                i += n
                break
        else:
            i += 1


def hint(toks):
    """structure codes in front of a segment, short"""
    out = []
    for t in toks:
        op = t.kind
        arg = int.from_bytes(t.raw[3:7], 'little') if len(t.raw) >= 7 else 0
        if op in HINT:
            h = HINT[op]
        elif 0x26 <= op <= 0x33:
            h = 'if'
        elif op == 0x34:
            h = 'elif'
        elif op == 0x37:
            h = 'random-of-%d' % arg
        elif op == 0x522:
            h = 'speaker-%d' % arg
        elif op == 0x51f:
            h = 'narration'
        elif op in s8msg.JUMP:
            h = 'jump'
        else:
            h = '..'
        if not (h == '..' and out and out[-1] == '..'):
            out.append(h)
    return ' '.join(out)


def show(b, m0=None, m1=None, todo=False):
    names, last = {}, None
    for k, seg in segments(b).items():
        m = k[1]
        if m0 is not None and (m == 'pre' or not m0 <= m <= (m0 if m1 is None else m1)):
            continue
        if not seg.text:
            continue
        en = read(b).get(k)
        if todo and english(seg) is not None:
            continue
        if m != last:
            print('#### message %d.%s' % (b, m))
            last = m
        h = hint(seg.before)
        if h:
            print('# ' + h)
        print(skey(k))
        print(seg.zh)
        if en is not None:
            print('= ' + en)
        print()
        find_names(seg.zh, names)
    if names:
        print('# names: ' + '; '.join('%s %s' % kv for kv in names.items()))


def zlen(s):
    return len(re.sub(r'\{[^}]*\}', '', s))


def stats(bs):
    tot = collections.Counter()
    for b in bs:
        c = collections.Counter()
        for k, seg in segments(b).items():
            if not seg.text:
                continue
            st = 'tl' if k in read(b) else 'tm' if english(seg) is not None else 'todo'
            c[st] += 1
            c[st + '_ch'] += zlen(seg.zh)
        if len(bs) < 40 or c['tl']:
            print('%3d  %5d translated, %5d by memory, %5d todo (%d characters todo)' % (
                b, c['tl'], c['tm'], c['todo'], c['todo_ch']))
        tot.update(c)
    print('total %d translated, %d by memory, %d todo; characters %d / %d / %d' % (
        tot['tl'], tot['tm'], tot['todo'], tot['tl_ch'], tot['tm_ch'], tot['todo_ch']))


# ---- build
def strings(text):
    """ASCII text -> pieces of at most STR_MAX bytes, cut in front of a space"""
    out = []
    while len(text) > STR_MAX:
        cut = text.rfind(' ', 1, STR_MAX)
        cut = cut if cut > 0 else STR_MAX
        out.append(text[:cut])
        text = text[cut:]
    return out + [text]


def tokens(seg, text):
    """English record -> the segment's new tokens (original leading/trailing breaks kept)"""
    out = []
    body = layout(seg, expand(text)) if seg.text else expand(text)
    for t in s8msg.parse_notation(seg.lead + body + seg.trail):
        if t.kind == 'S' and len(t.raw) > STR_MAX:
            out += [s8msg.Tok(0, 'S', p.encode('cp950') + b'\0') for p in strings(t.raw[:-1].decode('cp950'))]
        else:
            out.append(t)
    return out


def build_data():
    repl, n = {}, 0
    for b in blocks():
        segs = segments(b)
        for k in read(b):
            if k not in segs:
                raise SystemExit('%s: no such segment (run tl.py check)' % skey(k))
        for k, seg in segs.items():
            t = english(seg)
            if t is None:
                continue
            e, _ = problems(seg, t)
            if e:
                raise SystemExit('%s: %s (run tl.py check)' % (skey(k), e[0]))
            repl.setdefault(b, {})[k[1], k[2]] = tokens(seg, t)
            n += 1
    data = msgfile().build(segs=repl)
    s8msg.MsgFile(data)
    return data, n


def build():
    data, n = build_data()
    out = os.path.join(paths.BUILD, 'data')
    os.makedirs(out, exist_ok=True)
    open(os.path.join(out, 'M_MSG.S8'), 'wb').write(data)
    big = max(len(b.raw) for b in s8msg.MsgFile(data).blocks.values())
    print('wrote build/data/M_MSG.S8 (%d bytes, %d English segments; largest block %d)' % (len(data), n, big))


def main(argv):
    if not argv:
        print(__doc__)
        return 0
    cmd, args = argv[0], argv[1:]
    todo = '--todo' in args
    args = [x for x in args if x != '--todo']
    if cmd == 'show' and args:
        show(*[int(x) for x in args[:3]], todo=todo)
    elif cmd == 'apply' and len(args) == 2:
        return apply(int(args[0]), args[1])
    elif cmd == 'check':
        return 1 if check([int(x) for x in args] or blocks()) else 0
    elif cmd == 'stats':
        stats([int(x) for x in args] or blocks())
    elif cmd == 'build':
        build()
    else:
        print(__doc__)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
