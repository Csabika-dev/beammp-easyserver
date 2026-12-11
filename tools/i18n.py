"""Translations helper for the dashboard.

  python3 tools/i18n.py              how much of each language in dashboard/lang is translated
  python3 tools/i18n.py missing de   the English text that has no German translation yet
  python3 tools/i18n.py public de    the same for the public player pages (the "public" section)

It reads the English text straight out of the dashboard's source (dashboard/ui/src), so it is always up to date."""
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
def norm(t):
    t = re.sub(r"\s+", " ", t).strip()
    t = t.replace(M, "{}")
    t = re.sub(r"(\{\})(\s*\{\})+", "{}", t)
    return t
def add(t, where, text=False, into=None):
    """Note t as a text to translate (in keys, or in into). text: surely shown as text (a JSX text piece), so a
    single lower-case word ("open") is not taken for an id"""
    t = norm(t)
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


def activity_labels():
    """The activity log's labels (ACTION_LABELS in dashboard.py, read, not imported) as the Logs -> Activity log
    shows them. The log stores them in English; each row is translated on the page like any other text, with
    "{}" for a filled-in value ({action}, {name} ...). A value the log never fills in (not in SAFE_FIELDS) is
    left out, as describe_action leaves it out."""
    import ast
    with open(os.path.join(ROOT, "dashboard", "dashboard.py"), encoding="utf-8") as f:
        tree = ast.parse(f.read())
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
    with open(os.path.join(ROOT, "dashboard", "dashboard.py"), encoding="utf-8") as f:
        src = f.read()
    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "PUBLIC_KEYS" for t in node.targets):
            return list(ast.literal_eval(node.value))
    return []


if __name__ == "__main__":
    langs = lang_files()
    if len(sys.argv) >= 3 and sys.argv[1] == "missing":
        s = langs[sys.argv[2]]["strings"]
        for k in ENGLISH:
            if not s.get(k):
                print(k)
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
