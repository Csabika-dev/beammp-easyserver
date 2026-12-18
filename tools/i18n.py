"""Translations helper for the dashboard.

  python3 tools/i18n.py              how much of each language in dashboard/lang is translated
  python3 tools/i18n.py missing de   the English text that has no German translation yet (page and server texts)
  python3 tools/i18n.py server de    only the missing texts the server sends, each as FILE:LINE<TAB>text
  python3 tools/i18n.py public de    the same for the public player pages (the "public" section)

It reads the English text straight out of the dashboard's source (dashboard/ui/src), so it is always up to date.
Server texts (errors, notifications, health checks ...) are read from dashboard.py, modscan.py, guard.py and
modpacks.json; tools/server_texts_skip.txt lists the ones that stay English on purpose."""
import re, json, sys
import os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UI = os.path.join(ROOT, "dashboard", "ui")
code = open(os.path.join(UI, "src", "legacy.js"), encoding="utf-8").read()     # pages still drawn as HTML text
jsx = "\n".join(open(os.path.join(UI, "src", f), encoding="utf-8").read() for f in sorted(os.listdir(os.path.join(UI, "src"))) if f.endswith(".jsx"))   # the React part
html_head = open(os.path.join(UI, "head.html"), encoding="utf-8").read()
M = "\x00"
NL = "\x01"   # a \n line break inside a template string
templates, strings = [], []   # (text with M for ${}) ; (literal, plus_before, plus_after)

def skip_ws_back(i):
    while i >= 0 and code[i] in " \t\n": i -= 1
    return i

def parse(i, stop_brace=False):
    """Parse code from i; returns index after the closing } when stop_brace."""
    depth = 0
    n = len(code)
    while i < n:
        c = code[i]
        if c in "\"'":
            j = i + 1; buf = []
            while code[j] != c:
                if code[j] == "\\": buf.append(code[j:j+2]); j += 2; continue
                buf.append(code[j]); j += 1
            lit = "".join(buf)
            pb = code[skip_ws_back(i - 1)] == "+"
            k = j + 1
            while k < n and code[k] in " \t\n": k += 1
            pa = code[k] == "+" and code[k+1] != "+"
            strings.append((lit, pb, pa))
            i = j + 1; continue
        if c == "`":
            i = parse_template(i + 1); continue
        if c == "/" and code[i+1] == "/":
            i = code.index("\n", i); continue
        if c == "/" and code[i+1] == "*":
            i = code.index("*/", i) + 2; continue
        if c == "/":
            p = skip_ws_back(i - 1)
            prev = code[p] if p >= 0 else "("
            word = re.search(r"(\w+)$", code[:p+1])
            if prev in "(,=:[!&|?{};+-*%<>~^" or (word and word.group(1) in ("return", "typeof", "case")):
                j = i + 1; cls = False
                while True:
                    ch = code[j]
                    if ch == "\\": j += 2; continue
                    if ch == "[": cls = True
                    elif ch == "]": cls = False
                    elif ch == "/" and not cls: break
                    j += 1
                i = j + 1
                while i < n and code[i].isalpha(): i += 1
                continue
        if stop_brace:
            if c == "{": depth += 1
            elif c == "}":
                if depth == 0: return i + 1
                depth -= 1
        i += 1
    return i

def parse_template(i):
    buf = []
    while True:
        c = code[i]
        if c == "\\": buf.append(NL if code[i+1] == "n" else code[i+1]); i += 2; continue   # \n: a line break in a pop-up
        if c == "`": templates.append("".join(buf)); return i + 1
        if c == "$" and code[i+1] == "{":
            buf.append(M); i = parse(i + 2, stop_brace=True); continue
        buf.append(c); i += 1

parse(0)
# template strings (`...${x}...`) in the React files count as one text with {} for each ${x}
_legacy = code
code = re.sub(r"(?<![:\"'\w\\])//[^\n]*", "", jsx)
_i = code.find("`")
while _i >= 0:
    _i = code.find("`", parse_template(_i + 1))
code = _legacy

keys = {}
def norm(t, merge=True):
    """merge: "{} {}" -> "{}" (page code). Server texts keep each hole ("Lua script {} {}"), as 1.26 stored them."""
    t = re.sub(r"\s+", " ", t).strip()
    t = t.replace(M, "{}")
    if merge:
        t = re.sub(r"(\{\})(\s*\{\})+", "{}", t)
    return t
def add(t, where, text=False, into=None, merge=True):
    """Note t as a text to translate (in keys, or in into). text: surely shown as text (a JSX text piece), so a
    single lower-case word ("open") is not taken for an id"""
    t = norm(t, merge)
    t = t.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&#39;", "'").replace("&nbsp;", " ")
    letters = re.sub(r"\{\}", "", t)
    if not re.search(r"[A-Za-z]{2}", letters): return
    # one word that is a name to type or click, not to translate: /status, @BotFather, duckdns.org, x.zip, br-lan
    if text and " " not in t and re.search(r"^[/@]|\w\.\w|^[a-z]+(-[a-z]+)+$", t): return
    if not text and re.fullmatch(r"[\w\-./:#{}]+", t) and not re.search(r"[A-Z][a-z]", t) and " " not in t: return   # ids, classes, urls
    if re.fullmatch(r"\{\}[\w\-]+|[\w\-]+\{\}", t): return
    if t.startswith(("http", "/api/", "#", ".", "&", "M{}")) and not (text and t.startswith(". ")) or re.search(r"[;{}]\s*$", t.replace("{}", "")) : return
    if re.search(r"^(var\(|rgba?\(|\d+px|[a-z-]+:)", t) or t == "noopener noreferrer": return
    if t.startswith(("?", "[", "(prefers", "{}&")) or t in ("btn sm", "light dark", "Content-Type", "no language file", "Current", "ArrowDown", "ArrowUp", "Escape", "Control+K", "Ctrl K") or "px," in t or "++" in t or t.startswith(("main h1", "rotate(")): return
    (keys if into is None else into).setdefault(t, where)

ATTR_RE = re.compile(r'\b(placeholder|title|aria-label|alt)="([^"]*)"')
def html_text(h, where):
    for m in ATTR_RE.finditer(h):
        add(m.group(2), where + ":attr")
    # drop tags (they can contain markers in attributes)
    parts = re.split(r"<[^<>]*>", h)
    for p in parts:
        add(p, where)

for t in templates:
    if NL in t:   # a pop-up (confirm, alert): the page translates each line on its own
        for piece in t.split(NL):
            add(piece, "tpl")
        continue
    if "<" in t or ">" in t:
        html_text(t, "tpl")
    else:
        add(t, "tpl")
def unesc(x):
    return re.sub(r"\\(u\{?[0-9a-fA-F]+\}?|.)", lambda m: {"n": "\n", "t": " "}.get(m.group(1), m.group(1)) if not m.group(1).startswith("u") else chr(int(m.group(1).strip("u{}"), 16)), x)
for lit, pb, pa in strings:
    lit = unesc(lit)
    if "\n" in lit:
        pieces = [x for x in lit.split("\n")]
        for k, piece in enumerate(pieces):
            add(("{}" if pb and k == 0 else "") + piece + ("{}" if pa and k == len(pieces) - 1 else ""), "str")
        continue
    if "<" in lit and ">" in lit:
        html_text(lit, "str"); continue
    s = (("{}" if pb else "") + lit + ("{}" if pa else ""))
    # code-ish strings
    if re.fullmatch(r"[#.\[\w\-=\]\s:>\"*,()]+", lit) and (lit.startswith(("#", ".", "[")) or " " not in lit.strip()):
        if not re.search(r"^[A-Z][a-z]", lit): continue
    add(s, "str")
html_text(re.sub(r"<style[\s\S]*?</style>", "", html_head), "head")

# The page translates what the browser shows: every text node (trimmed) and the placeholder, title and
# aria-label of each element, but nothing inside script, style, textarea, code, pre, .mono, .log, .chatbox or
# [data-notr] (NO_TR in legacy.js). React makes one text node of each piece of text between tags and {...}.
NO_TR_TAGS = {"script", "style", "textarea", "code", "pre"}
NO_TR_CLASS = re.compile(r"""(?<![\w-])(mono|log|chatbox)(?![\w-])""")
JS_KEYWORDS_BEFORE_EXPR = ("return", "case", "default", "typeof", "void", "yield", "await", "in", "of", "else", "do")


class JSX:
    """A small reader for the React files: it tells JavaScript from JSX, so the text between tags is found
    (also right after a tag without attributes, <h2>Basics</h2>), and code such as "a > b" is never taken
    for text. It gives:
      texts        the text pieces between tags and {...} (one text node each on the page); text_at: where
      attr_strings where each "..." attribute value starts -> the attribute's name (JSX does not read \\ in
                   them as an escape)
      quiet        where each "..." starts that is shown inside a part the page never translates (.mono ...)
      shown        where each "..." starts that is a whole {...} shown as text
      templates    the text parts of each `...`
    """
    def __init__(self, src):
        self.s, self.n = src, len(src)
        self.texts, self.text_at, self.attr_strings, self.quiet = [], [], {}, set()
        self.shown = set()    # {"Off"}, {on ? "on" : "off"}, {name || "owner"}
        self.templates = []   # (start, end)
        # components that only wrap their children in a part the page skips: <Mono>sudo ...</Mono> (ui.jsx)
        self.quiet_components = {name for name, tag, attrs in re.findall(
            r"\b(?:const|function)\s+([A-Z]\w*)\s*=?\s*\(\{\s*children\s*\}\)\s*=>\s*<(\w+)([^<>]*)>\{children\}", src)
            if self.quiet_tag(tag, attrs)}

    def prev_sig(self, i):
        """The last character before i that is not a space, and the word that ends there."""
        j = i - 1
        while j >= 0 and self.s[j] in " \t\r\n": j -= 1
        if j < 0: return "(", ""
        w = re.search(r"[A-Za-z_$][\w$]*$", self.s[max(0, j - 20):j + 1])
        if self.s[j] == ">" and j > 0 and self.s[j - 1] == "=": return "=>", ""
        return self.s[j], (w.group(0) if w else "")

    def jsx_starts(self, i):
        """Is the < at i the start of a JSX element (and not "less than")?"""
        nx = self.s[i + 1:i + 2]
        if not (nx.isalpha() or nx == ">"): return False
        c, word = self.prev_sig(i)
        if word: return word in JS_KEYWORDS_BEFORE_EXPR
        return c == "=>" or c in "(,=:[!&|?{};}"

    def skip_string(self, i):
        q = self.s[i]; j = i + 1
        while j < self.n and self.s[j] != q:
            if self.s[j] == "\\": j += 1
            elif self.s[j] == "\n" and q != "`": break
            j += 1
        return j + 1

    def template(self, i):
        """A `...${x}...` from its first ` ; returns the index after it. The text parts (not the ${x}) are noted."""
        s, n = self.s, self.n
        part = i   # where the current text part starts (with its ` or })
        i += 1
        while i < n and s[i] != "`":
            if s[i] == "\\": i += 2; continue
            if s.startswith("${", i):
                self.templates.append((part, i + 2))
                i = self.code(i + 2); part = i - 1; continue
            i += 1
        self.templates.append((part, i + 1))
        return i + 1

    def without_templates(self):
        """The source with the text parts of each `...` blanked out (they were read above, with the legacy
        code); the code in their ${...} stays, so its "..." texts are read like any other. Every place stays
        where it was."""
        out = list(self.s)
        for a, b in self.templates:
            for k in range(a, b):
                if out[k] != "\n": out[k] = " "
        return "".join(out)

    def code(self, i, quiet=False, child=False):
        """JavaScript from i up to the } that closes it (or the end). quiet: a {...} shown inside a part the
        page does not translate, so its own "..." texts (not ones passed to a call) are not looked up."""
        depth = paren = 0
        s, n = self.s, self.n
        while i < n:
            c = s[i]
            if c == "`":
                i = self.template(i); continue
            if c in "\"'":
                start = i
                if quiet and paren == 0: self.quiet.add(i)
                i = self.skip_string(i)
                if child and not quiet and paren == 0 and depth == 0:
                    p, w = self.prev_sig(start)
                    k = i
                    while k < n and s[k] in " \t\r\n": k += 1
                    if not w and (p in "{?:" or s[max(0, start - 3):start].strip() in ("||", "&&", "??")) and s[k:k + 1] in "}:":
                        self.shown.add(start)
                continue
            if c == "/" and s[i + 1:i + 2] == "/":
                k = s.find("\n", i); i = n if k < 0 else k; continue
            if c == "/" and s[i + 1:i + 2] == "*":
                k = s.find("*/", i); i = n if k < 0 else k + 2; continue
            if c == "/":
                p, word = self.prev_sig(i)
                if (not word and (p == "=>" or p in "(,=:[!&|?{};+-*%<>~^")) or word in JS_KEYWORDS_BEFORE_EXPR:
                    j = i + 1; cls = False
                    while j < n and s[j] != "\n":
                        ch = s[j]
                        if ch == "\\": j += 2; continue
                        if ch == "[": cls = True
                        elif ch == "]": cls = False
                        elif ch == "/" and not cls: break
                        j += 1
                    i = j + 1; continue
            if c == "<" and self.jsx_starts(i):
                i = self.element(i, False); continue
            if c in "([": paren += 1
            elif c in ")]": paren = max(0, paren - 1)
            elif c == "{": depth += 1
            elif c == "}":
                if depth == 0: return i + 1
                depth -= 1
            i += 1
        return i

    def element(self, i, quiet):
        """A JSX element from its < ; returns the index after it."""
        s, n = self.s, self.n
        m = re.compile(r"<([A-Za-z][\w.:-]*)?").match(s, i)
        name = m.group(1) or ""
        i = m.end()
        attrs = ""
        while i < n:   # the opening tag
            c = s[i]
            if c == "/" and s[i + 1:i + 2] == ">": return i + 2
            if c == ">": i += 1; break
            if c in "\"'":
                an = re.search(r"([\w-]+)\s*=\s*$", attrs)
                self.attr_strings[i] = an.group(1) if an else ""
                k = s.find(c, i + 1)
                if k < 0: return n
                attrs += s[i:k + 1]; i = k + 1; continue
            if c == "{":
                k = self.code(i + 1); attrs += s[i:k]; i = k; continue
            attrs += c; i += 1
        if self.quiet_tag(name, attrs) or name in self.quiet_components:
            quiet = True
        return self.children(i, quiet)

    @staticmethod
    def quiet_tag(name, attrs):
        """Does the page skip what is inside this tag (NO_TR in legacy.js)?"""
        # a class the page skips, written as className="mono small" or className={"mono"}
        classes = " ".join(a + b for a, b in re.findall(r"\bclassName=(?:\"([^\"]*)\"|\{\"([^\"]*)\"\})", attrs))
        return name.lower() in NO_TR_TAGS or bool(re.search(r"(?<![\w-])data-notr\b", attrs) or NO_TR_CLASS.search(classes))

    def children(self, i, quiet):
        s, n = self.s, self.n
        start = i
        while i < n:
            c = s[i]
            if c in "<{":
                if not quiet: self.texts.append(s[start:i]); self.text_at.append(start)
                if c == "{":
                    i = self.code(i + 1, quiet, child=True)
                elif s[i + 1:i + 2] == "/":   # </name> : the end of this element
                    k = s.find(">", i)
                    return n if k < 0 else k + 1
                else:
                    i = self.element(i, quiet)
                start = i; continue
            i += 1
        return i

    def run(self):
        i = 0
        while i < self.n:
            i = self.code(i)   # a stray } at the top level: go on after it
        return self


def is_command(t):
    """A shell command shown to be copied (sudo beammp reset-login ...): it stays English, ..."""
    if re.fullmatch(r"(?:sudo|curl|wget|limactl|docker|bash|apt|beammp|python3?|systemctl|chmod|cd) [^A-Z]*", t): return True
    # ... or a chat command to type in the game (/race join, /buy title Drifter): translating it would break it
    return bool(re.fullmatch(r"/[a-z][\w/-]*(?: [^ \-][^ ]*){0,3}", t)) and not t.endswith(".")


# React (the .jsx files)
CODE_ATTR = r"(?:className|cls|k|key|type|autoComplete|inputMode|rel|target|href|kind|role|shapeRendering|fill|viewBox|value|name|n|d|x|y|width|height|style)"


def read_jsx(src, add):
    """The texts of React source src (the .jsx files, joined), each given to add(text, "jsx", text=...):
    the text between tags, the attributes people read, and quoted text that isn't code. Template strings
    (`...`) are not given: they are read with the legacy code above. Returns the JSX reader."""
    src = re.sub(r"(?<![:\"'\w\\])//[^\n]*", "", src)   # comments (not the // in https:// or in a /^https:\/\// pattern)
    rd = JSX(src).run()
    src = rd.without_templates()
    for t in rd.texts:
        t = re.sub(r"\s+", " ", t).strip()
        if t and not is_command(t): add(t, "jsx", text=True)
    for m in re.finditer(r'(\b' + CODE_ATTR + r'=)?"((?:[^"\\\n]|\\.)*)"', src):
        if m.group(1) or m.start() in rd.quiet: continue   # (shown in a part the page doesn't translate)
        lit = m.group(2) if m.start() in rd.attr_strings else unesc(m.group(2))   # placeholder="D:\..." is not an escape
        if re.search(r"(className|cls)=\{[^}]*$", src[max(0, m.start() - 60):m.start()]): continue   # class names
        if re.search(r"\b(querySelector(All)?|closest|matches)\(\s*$", src[max(0, m.start() - 40):m.start()]): continue   # CSS selectors
        if rd.attr_strings.get(m.start()) in ("placeholder", "title", "aria-label"):   # read by the page, even "e.g. covet"
            if not (" " not in lit and "@" not in lit and re.search(r"\w\.\w", lit)): add(lit, "jsx")   # (not a bare x.apps.google...)
            continue
        if is_command(lit): continue
        b4, af = src[:m.start()].rstrip()[-1:], src[m.end():].lstrip()[:2]
        pb, pa = bool(lit) and b4 == "+", bool(lit) and af[:1] == "+" and af != "++"
        if m.start() in rd.shown and not pb and not pa:   # {"off"}: a whole text of its own
            add(lit, "jsx", text=True); continue
        if "\n" in lit:   # a pop-up: each line is translated on its own
            pieces = lit.split("\n")
            for k, piece in enumerate(pieces):
                add(("{}" if pb and k == 0 else "") + piece + ("{}" if pa and k == len(pieces) - 1 else ""), "jsx")
            continue
        if pb: lit = "{}" + lit
        if pa: lit = lit + "{}"
        if re.fullmatch(r"[#.\[\w\-=\]\s:>\"*,()/]+", lit) and not re.search(r"^[A-Z][a-z]", lit) and not re.search(r"[a-z] [A-Za-z]", lit):
            continue
        add(lit, "jsx")
    return rd


_jsx = read_jsx(jsx, add)

# Quick search (Ctrl+K, extras.jsx) shows each place's name through the page's translation: the 2nd item of each
# PLACES row in search-places.js (the 3rd, the extra words, is only for matching and is not shown)
_places = open(os.path.join(UI, "src", "search-places.js"), encoding="utf-8").read()
for _m in re.finditer(r'^\s*\[\s*"[^"]*"\s*,\s*"((?:[^"\\]|\\.)*)"', _places, re.M):
    add(unesc(_m.group(1)), "places")


_TREES = {}


def _tree(path):
    """The parsed source of a file (ast.parse: read, never run), parsed once and shared."""
    import ast
    if path not in _TREES:
        with open(path, encoding="utf-8") as f:
            _TREES[path] = ast.parse(f.read())
    return _TREES[path]


def activity_labels():
    """The activity log's labels (ACTION_LABELS in dashboard.py, read, not imported) as the Logs -> Activity log
    shows them. The log stores them in English; each row is translated on the page like any other text, with
    "{}" for a filled-in value ({action}, {name} ...). A value the log never fills in (not in SAFE_FIELDS) is
    left out, as describe_action leaves it out."""
    import ast
    tree = _tree(os.path.join(ROOT, "dashboard", "dashboard.py"))
    labels, safe = [], ()
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for t in node.targets:
            if getattr(t, "id", "") == "ACTION_LABELS":
                labels += list(ast.literal_eval(node.value).values())
            elif getattr(t, "id", "") == "SAFE_FIELDS":
                safe = ast.literal_eval(node.value)
            elif isinstance(t, ast.Subscript) and getattr(t.value, "id", "") == "ACTION_LABELS":
                labels.append(ast.literal_eval(node.value))
    fill = lambda m: "{}" if m.group(1) in safe else ""
    return [re.sub(r"\s+", " ", re.sub(r"\{(\w+)\}", fill, x)).strip(" :") for x in labels]


for _t in activity_labels():
    add(_t, "activity")


def demo_texts():
    """(1.27) The website demo's own texts: the DEMO_TEXTS list in dashboard/ui/demo/mock.js (banner, demo messages).
    The demo is the real page, so they are translated in dashboard/lang like any other page text."""
    p = os.path.join(UI, "demo", "mock.js")
    if not os.path.exists(p):
        return []
    m = re.search(r"DEMO_TEXTS\s*=\s*\[([\s\S]*?)\];", open(p, encoding="utf-8").read())
    return [unesc(x) for x in re.findall(r'"((?:[^"\\\n]|\\.)*)"', m.group(1))] if m else []


for _t in demo_texts():
    add(_t, "demo", text=True)
ENGLISH = sorted(keys)


def lang_files():
    d = os.path.join(ROOT, "dashboard", "lang")
    return {f[:-5]: json.load(open(os.path.join(d, f), encoding="utf-8")) for f in sorted(os.listdir(d)) if f.endswith(".json")}


def coverage(strings):
    done = [k for k in ENGLISH if strings.get(k)]
    return len(done) / max(1, len(ENGLISH))


def public_keys():
    """The English texts of the public player pages: PUBLIC_KEYS in dashboard.py (read, not imported)."""
    import ast
    for node in _tree(os.path.join(ROOT, "dashboard", "dashboard.py")).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "PUBLIC_KEYS" for t in node.targets):
            return list(ast.literal_eval(node.value))
    return []


# ---- Server texts (1.27) ------------------------------------------------------------------------------------------
# Texts that dashboard.py (and modscan.py, guard.py) send to the page: errors, notifications, health lines, the log
# explainer, template / preset / plugin descriptions. The page translates them with tr() like any other text. They
# are found by reading the source with ast (never run) at the places where a text is "sent to the page" (sinks).
SERVER_FILES = ("dashboard.py", "modscan.py", "guard.py")
SKIP_FILE = os.path.join(ROOT, "tools", "server_texts_skip.txt")
# values under these keys (in a {...} or in x["key"] = ...) are shown on the page
SINK_KEYS = {"error", "note", "msg", "message", "title", "about", "why", "what", "fix", "label", "detail", "text",
             "notes", "license", "verdict"}
# a check row ({"name": ..., "state": ..., "detail": ...}, Health -> Network): its name is shown too
ROW_KEYS = {"name"}
# data tables: name -> which items of each row are shown (None: the row / value itself). "func.name": a table
# that is local to one function
SINK_TABLES = {"LOG_RULES": (3, 4, 5), "PERM_GROUPS": (1, 2), "VEH_PRESETS": (0, 1), "REPO_CATS": (1,),
               "REPO_ORDERS": None, "EVENT_GAMES": None, "connection_doctor.reasons": (0, 1),
               "MAGIC": (1,), "LUA_PATTERNS": (1,)}     # (the last two: modscan.py mod check reasons)
# lists whose items are shown: modscan's mod check reasons (flag(level, msg) in builtin_checks), the Health ->
# Network tips, the notes of a toast
SINK_LISTS = {"reasons", "tips", "notes"}
# functions whose every returned text is shown (a text that comes back from a small helper)
RETURN_FUNCS = {"nat_tip", "mods_reused_note"}
# modscan.py: return "blocked", [reason, ...], note
SCAN_VERDICTS = {"clean", "blocked", "warning"}
# functions that look like a helper (a parameter goes into "title" / "message") but send the text elsewhere, not
# to the page: the owner's own webhook
NOT_HELPERS = {"custom_webhook_send"}
# a plain literal that is filled in later ("Couldn't read the results: %s", kept in a table, used with % elsewhere)
PCT_LATER = re.compile(r"%(?:\(\w+\))?[-#0 +]*\d*(?:\.\d+)?[sd]")


def _pct_holes(s):
    """"... %s ... %.1f ... %%" -> each conversion as a hole (M), %% as %."""
    return re.sub(r"%(?:\([^)]*\))?[-#0 +]*(?:\*|\d+)?(?:\.(?:\*|\d+))?[sdirfgeExXcoaG%]",
                  lambda m: "%" if m.group(0) == "%%" else M, s)


def _fmt_holes(s):
    """"... {} ... {x:.1f} ... {{" (str.format) -> each {...} as a hole (M), {{ / }} as a brace."""
    s = s.replace("{{", "\x02").replace("}}", "\x03")
    s = re.sub(r"\{[^{}]*\}", M, s)
    return s.replace("\x02", "{").replace("\x03", "}")


class _Sweep:
    """One pass over one parsed file; .found gets (text, line, function names around it)."""
    MAX_ALTS = 32

    def __init__(self, tree):
        import ast
        self.ast = ast
        self.found = []
        self.module_names = self._names(tree.body, top=True)
        self.funcs = []          # the function nodes around the current node, outermost first
        self.helpers = []
        self.helpers = [self._helpers_of(tree, top=True)]   # per scope: name -> {param index or name: True}
        self._fnames = {}
        self.visit(tree)

    # -- names and their string values
    def _names(self, body, top=False):
        ast = self.ast
        out = {}
        nodes = body if top else [n for b in body for n in ast.walk(b)]
        for n in nodes:
            if isinstance(n, ast.Assign):
                for t in n.targets:
                    if isinstance(t, ast.Name):
                        out.setdefault(t.id, []).append(n.value)
                    elif isinstance(t, ast.Tuple) and isinstance(n.value, ast.Tuple) and len(t.elts) == len(n.value.elts):
                        for a, b in zip(t.elts, n.value.elts):
                            if isinstance(a, ast.Name):
                                out.setdefault(a.id, []).append(b)
        return out

    def _lookup(self, name, depth):
        for f in reversed(self.funcs):
            if f not in self._fnames:
                self._fnames[f] = self._names(f.body)
            if name in self._fnames[f]:
                vals = self._fnames[f][name]
                break
        else:
            vals = self.module_names.get(name, [])
        out = []
        for v in vals:
            out += self.alts(v, top=True, depth=depth + 1)
        return out or [M]

    # -- an expression -> every text it can give (M for a part filled in at run time)
    def alts(self, node, top=True, depth=0):
        ast = self.ast
        if depth > 3:
            return [M]
        if isinstance(node, ast.Constant):
            return [node.value] if isinstance(node.value, str) else [M]
        if isinstance(node, ast.JoinedStr):
            parts = []
            for v in node.values:
                if isinstance(v, ast.Constant):
                    parts.append([str(v.value)])
                elif isinstance(v, ast.FormattedValue) and isinstance(v.value, (ast.IfExp, ast.BoolOp, ast.Constant)):
                    parts.append(self.alts(v.value, top=False, depth=depth))
                else:
                    parts.append([M])
            return self._product(parts)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
            left = self.alts(node.left, top=False, depth=depth)
            if all(x == M for x in left):
                return [M]
            args = node.right.elts if isinstance(node.right, ast.Tuple) else [node.right]
            fills = [self._may_be_empty(a, depth) for a in args]
            out = []
            for x in left:
                out += self._pct_fill(x, fills)
            return self._uniq(out)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return self._product([self.alts(node.left, top=False, depth=depth),
                                  self.alts(node.right, top=False, depth=depth)])
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format" \
                and isinstance(node.func.value, (ast.Constant, ast.BinOp, ast.JoinedStr)):
            return [_fmt_holes(x) for x in self.alts(node.func.value, top=False, depth=depth)]
        if isinstance(node, ast.IfExp):
            return self._uniq(self.alts(node.body, top, depth) + self.alts(node.orelse, top, depth))
        if isinstance(node, ast.BoolOp):
            out = []
            for v in node.values:
                out += self.alts(v, top, depth)
            return self._uniq(out)
        if isinstance(node, ast.Name) and top:
            return self._uniq(self._lookup(node.id, depth))
        return [M]

    def _may_be_empty(self, node, depth):
        """A %-value that is a choice between "" and a phrase ("" if win else " and click Yes ..."): its texts.
        Such a text is written out in full, once per choice (as 1.26 stored them). A plural ending ("" if n == 1
        else "s") stays a hole, as 1.26 stored it: since 1.27 the page's tr() lets a hole right after a lower-case
        letter be empty, so the singular is translated through the same key (see loadLang in legacy.js).
        None: a normal hole. (x or "" is a fallback, not a choice: it stays a hole.)"""
        ast = self.ast
        if not isinstance(node, ast.IfExp):
            return None
        alts = self.alts(node, top=False, depth=depth)
        if "" in alts and not all(re.fullmatch(r"[a-z]{1,3}", a) for a in alts if a):
            return alts
        return None

    def _pct_fill(self, s, fills):
        """"... %s ... %d ..." % values -> the texts: a choice that can be "" is written out, every other
        conversion becomes a hole (M), %% becomes %."""
        convs = list(re.finditer(r"%(\([^)]*\))?[-#0 +]*(\*|\d+)?(?:\.(\*|\d+))?[sdirfgeExXcoaG%]", s))
        if not any(fills) or any(m.group(2) == "*" or m.group(3) == "*" for m in convs):
            return [_pct_holes(s)]
        parts, at, i = [], 0, 0
        for m in convs:
            parts.append([s[at:m.start()]])
            at = m.end()
            if m.group(0) == "%%":
                parts.append(["%"])
                continue
            fill = fills[i] if m.group(1) is None and i < len(fills) else None
            i += 1
            parts.append(fill or [M])
        parts.append([s[at:]])
        out = self._product(parts)
        return out if len(out) < self.MAX_ALTS else [_pct_holes(s)]

    @staticmethod
    def _uniq(xs):
        seen, out = set(), []
        for x in xs:
            if x not in seen:
                seen.add(x); out.append(x)
        return out

    def _product(self, parts):
        out = [""]
        for p in parts:
            p = self._uniq(p)
            if len(out) * len(p) > self.MAX_ALTS:
                p = [M]
            out = [a + b for a in out for b in p]
        return self._uniq(out)

    # -- where a text is sent to the page
    def sink_args(self, call):
        """The positions (int) and keyword names (str) of a call's arguments that are shown on the page."""
        ast = self.ast
        f = call.func
        if isinstance(f, ast.Attribute):
            owner = f.value.attr if isinstance(f.value, ast.Attribute) else getattr(f.value, "id", "")
            if f.attr == "fail":
                return (1, "msg")
            if f.attr == "add" and owner.endswith("notifier"):
                return (1, 2, "title", "message")
            if f.attr == "raise_" and owner == "alerts":
                return (1, 2, "title", "message")
            if f.attr == "seen" and owner == "alerts":
                return (3, 4, "title", "message")
            if f.attr == "append" and owner in SINK_LISTS:
                return (0,)
            return ()
        if isinstance(f, ast.Name):
            if f.id == "activity":
                return (1, "action")
            if f.id == "dict":
                return tuple(SINK_KEYS)
            for scope in reversed(self.helpers):
                if f.id in scope:
                    return tuple(scope[f.id])
        return ()

    def _helpers_of(self, node, top=False):
        """Functions defined right in node (a file or a function) whose parameter goes straight into a sink: a
        call of one counts like the sink itself (one level deep)."""
        ast = self.ast
        out = {}
        defs = node.body if top else [n for n in ast.walk(node) if n is not node]
        for d in defs:
            if not isinstance(d, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            params = [a.arg for a in d.args.args]
            hit = set()
            for n in ast.walk(d):
                vals = []
                if isinstance(n, ast.Dict):
                    vals = [v for k, v in self._dict_sinks(n)]
                elif isinstance(n, ast.Assign):
                    vals = [v for t, v in self._key_targets(n)]
                elif isinstance(n, ast.Call):
                    pos = self._basic_sink_args(n)
                    vals = [a for i, a in enumerate(n.args) if i in pos] + [k.value for k in n.keywords if k.arg in pos]
                for v in vals:
                    if isinstance(v, ast.Name) and v.id in params:
                        hit.add(v.id)
            if hit and d.name not in NOT_HELPERS:
                out[d.name] = {params.index(p) for p in hit} | hit
        return out

    def _dict_sinks(self, node):
        """The (key, value) pairs of a {...} that are shown on the page."""
        ast = self.ast
        keys = {k.value for k in node.keys if isinstance(k, ast.Constant)}
        want = SINK_KEYS | (ROW_KEYS if "state" in keys else set())
        return [(k, v) for k, v in zip(node.keys, node.values) if isinstance(k, ast.Constant) and k.value in want]

    def _basic_sink_args(self, call):
        save, self.helpers = self.helpers, []
        try:
            return self.sink_args(call)
        finally:
            self.helpers = save

    def _key_targets(self, node):
        """x["error"] = v and a, x["note"] = b, v: (target, value) pairs with a sink key."""
        ast = self.ast
        out = []
        for t in node.targets:
            pairs = [(t, node.value)]
            if isinstance(t, ast.Tuple) and isinstance(node.value, ast.Tuple) and len(t.elts) == len(node.value.elts):
                pairs = list(zip(t.elts, node.value.elts))
            for a, b in pairs:
                if isinstance(a, ast.Subscript) and isinstance(a.slice, ast.Constant) and a.slice.value in SINK_KEYS:
                    out.append((a, b))
        return out

    # -- the walk
    def emit(self, node, value=None):
        value = node if value is None else value
        if isinstance(value, (self.ast.List, self.ast.Tuple)):   # "notes": ["...", "..."]
            for e in value.elts:
                self.emit(e)
            return
        names = tuple(f.name for f in self.funcs)
        for t in self.alts(value, top=True):
            if M not in t and PCT_LATER.search(t):
                t = _pct_holes(t)
            if t != M:
                self.found.append((t, node.lineno, names))

    def table(self, name, value):
        ast = self.ast
        if name not in SINK_TABLES:
            return
        idx = SINK_TABLES[name]
        rows = value.values if isinstance(value, ast.Dict) else value.elts if isinstance(value, (ast.List, ast.Tuple)) else []
        for row in rows:
            if idx is None:
                self.emit(row)
            elif isinstance(row, (ast.Tuple, ast.List)):
                for i in idx:
                    if i < len(row.elts):
                        self.emit(row.elts[i])

    def visit(self, node):
        ast = self.ast
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            self.funcs.append(node)
            self.helpers.append(self._helpers_of(node))
            for b in node.body:
                self.visit(b)
            self.helpers.pop(); self.funcs.pop()
            return
        if isinstance(node, ast.Call):
            pos = self.sink_args(node)
            for i, a in enumerate(node.args):
                if i in pos:
                    self.emit(a)
            for k in node.keywords:
                if k.arg in pos:
                    self.emit(k.value)
        elif isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call) \
                and getattr(node.exc.func, "id", "") in ("ValueError", "RuntimeError") and node.exc.args:
            self.emit(node.exc.args[0])
        elif isinstance(node, ast.Dict):
            for k, v in self._dict_sinks(node):
                self.emit(v)
        elif isinstance(node, ast.Return) and node.value is not None:
            if self.funcs and self.funcs[-1].name in RETURN_FUNCS:
                self.emit(node.value)
            v = node.value
            if isinstance(v, ast.Tuple) and len(v.elts) >= 2 and isinstance(v.elts[0], ast.Constant) \
                    and v.elts[0].value in SCAN_VERDICTS:
                for e in v.elts[1:3]:
                    self.emit(e)
        elif isinstance(node, ast.Assign):
            for t, v in self._key_targets(node):
                self.emit(v)
            for t in node.targets:
                if isinstance(t, ast.Name):
                    if not self.funcs:
                        self.table(t.id, node.value)
                    else:
                        self.table(self.funcs[-1].name + "." + t.id, node.value)
        for child in ast.iter_child_nodes(node):
            self.visit(child)


def _server_sweep(src=None):
    """Every server text: a list of (text as tr() matches it, "file:line", function names around it)."""
    import ast
    out = []
    if src is not None:
        files = [("src", ast.parse(src))]
    else:
        files = [(f, _tree(os.path.join(ROOT, "dashboard", f))) for f in SERVER_FILES]
    for name, tree in files:
        for t, line, funcs in _Sweep(tree).found:
            out.append((t, "%s:%d" % (name, line), funcs))
    if src is None:   # the mod packs page shows each pack's name, description and theme through tr()
        path = os.path.join(ROOT, "dashboard", "modpacks.json")
        raw = open(path, encoding="utf-8").read()
        lines = raw.split("\n")
        for p in json.loads(raw).get("packs", []):
            for k in ("name", "desc", "theme"):
                v = p.get(k)
                if isinstance(v, str):
                    at = next((i + 1 for i, l in enumerate(lines) if json.dumps(v, ensure_ascii=False) in l), 0)
                    out.append((v, "modpacks.json:%d" % at, ()))
    return out


def read_skip(path=SKIP_FILE):
    """The skip file: (texts, function names). One entry per line, # comments, "@name" for a whole function."""
    texts, funcs = set(), set()
    if os.path.exists(path):
        for line in open(path, encoding="utf-8-sig"):   # (-sig: a file saved by Windows Notepad starts with a BOM)
            line = line.rstrip("\r\n").strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("@"):
                funcs.add(line[1:].strip())
            else:
                texts.add(norm(line, merge=False))
    return texts, funcs


def server_texts(src=None, skip=None):
    """{text: "file:line"}: the English texts the server sends to the page, each written the way tr() on the page
    matches it ({} for a value filled in at run time). src: read this Python source instead of the real files.
    skip: (texts, function names) to leave out, as read_skip() gives them (None: leave nothing out)."""
    texts, funcs = skip or (set(), set())
    found = {}
    for t, where, around in _server_sweep(src):
        if funcs and funcs.intersection(around):
            continue
        add(t, where, into=found, merge=False)
    for t in texts:
        found.pop(t, None)
    return found


def server_wanted():
    """The server texts to translate: server_texts() minus the skip file."""
    return server_texts(skip=read_skip())


def server_function_names():
    """Every function name in the server files (to check that each @name in the skip file still exists)."""
    import ast
    return {n.name for f in SERVER_FILES for n in ast.walk(_tree(os.path.join(ROOT, "dashboard", f)))
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")   # (Windows: "missing de > file.txt" with a → in a text)
    except (AttributeError, ValueError):
        pass
    langs = lang_files()
    if len(sys.argv) >= 3 and sys.argv[1] == "missing":
        s = langs[sys.argv[2]]["strings"]
        for k in ENGLISH:
            if not s.get(k):
                print(k)
        ui = set(ENGLISH)
        for k in sorted(server_wanted()):   # (1.27) and the texts the server sends, each text once
            if k not in ui and not s.get(k):
                print(k)
    elif len(sys.argv) >= 3 and sys.argv[1] == "server":
        s = langs[sys.argv[2]]["strings"]
        for k, where in sorted(server_wanted().items(), key=lambda kv: (kv[1].split(":")[0], int(kv[1].split(":")[1]), kv[0])):
            if not s.get(k):
                print("%s\t%s" % (where, k))
    elif len(sys.argv) >= 3 and sys.argv[1] == "public":
        s = langs[sys.argv[2]].get("public") or {}
        for k in public_keys():
            if not s.get(k):
                print(k)
    else:
        print("%d English texts in the dashboard" % len(ENGLISH))
        for code, d in langs.items():
            print("  %-6s %-10s %5.1f%% translated" % (code, d.get("language", "?"), coverage(d.get("strings", {})) * 100))
        pub = public_keys()
        print("%d English texts on the public player pages" % len(pub))
        for code, d in langs.items():
            s = d.get("public") if isinstance(d.get("public"), dict) else {}
            print("  %-6s %-10s %5.1f%% translated" % (code, d.get("language", "?"), 100.0 * sum(1 for k in pub if s.get(k)) / max(1, len(pub))))
        srv = server_wanted()
        print("%d English texts sent by the server" % len(srv))
        for code, d in langs.items():
            s = d.get("strings", {})
            print("  %-6s %-10s %5.1f%% translated" % (code, d.get("language", "?"), 100.0 * sum(1 for k in srv if s.get(k)) / max(1, len(srv))))
