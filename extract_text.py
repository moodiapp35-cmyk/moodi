"""HTML/Jinja/JS доторх монгол текстийг бүрэн гаргаж CSV болгоно (үсэг таслахгүй)."""
import csv, re, sys, pathlib
from html.parser import HTMLParser

CYR = re.compile(r'[А-Яа-яӨөҮүЁё]')
JINJA = re.compile(r'\{%.*?%\}|\{#.*?#\}', re.S)      # {% ... %} ба {# ... #}
ATTRS = {'placeholder', 'title', 'alt', 'aria-label', 'label', 'value'}
JS_STR = re.compile(r"'([^'\n]*)'|\"([^\"\n]*)\"|`([^`]*)`")

def norm(s): return ' '.join(s.split())

class Parser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.rows, self.stack = [], []
    def add(self, text, kind):
        t = norm(text)
        if t and CYR.search(t): self.rows.append((self.getpos()[0], t, kind))
    def handle_starttag(self, tag, attrs):
        if tag not in ('br', 'img', 'input', 'meta', 'link', 'hr'): self.stack.append(tag)
        for k, v in attrs:
            if k in ATTRS and v:
                for seg in JINJA.split(v): self.add(seg, 'attr:' + k)
    def handle_startendtag(self, tag, attrs):
        for k, v in attrs:
            if k in ATTRS and v:
                for seg in JINJA.split(v): self.add(seg, 'attr:' + k)
    def handle_endtag(self, tag):
        if tag in self.stack:
            while self.stack and self.stack.pop() != tag: pass
    def handle_data(self, data):
        cur = self.stack[-1] if self.stack else ''
        if cur == 'style': return
        if cur == 'script':
            for m in JS_STR.finditer(data):
                s = next(g for g in m.groups() if g is not None)
                self.add(s, 'js')
            return
        for seg in JINJA.split(data): self.add(seg, 'text')
    def handle_entityref(self, name): pass
    def handle_charref(self, name): pass

def main(root, out):
    rows, n = [], 0
    for p in sorted(pathlib.Path(root).rglob('*.html')):
        pr = Parser(); pr.feed(p.read_text(encoding='utf-8'))
        seen = set()
        for line, text, kind in pr.rows:
            if (text, kind) in seen: continue
            seen.add((text, kind)); n += 1
            rows.append([n, str(p.relative_to(root)), line, text, kind])
    with open(out, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f); w.writerow(['id', 'файл', 'мөр', 'одоогийн_текст', 'төрөл']); w.writerows(rows)
    print(len(rows), 'мөр ->', out)

if __name__ == '__main__': main(sys.argv[1], sys.argv[2])
