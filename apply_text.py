"""засвартай CSV-г файлууд руу оруулна. Анхдагчаар зөвхөн шалгана (dry-run); --write өгвөл бичнэ."""
import csv, re, sys, shutil, pathlib, collections

PH = re.compile(r'\{\{.*?\}\}|\$\{.*?\}|\{[a-z_0-9.]+\}', re.S)   # {{x}}, ${x}, {x}

def pattern(old): return r'\s+'.join(re.escape(w) for w in old.split())

def main(root, csv_path, write=False, replace_all=False):
    root = pathlib.Path(root); by_file = collections.defaultdict(list); skipped = []; stats = collections.Counter()
    with open(csv_path, encoding='utf-8-sig', newline='') as f:
        for n, r in enumerate(csv.DictReader(f), start=2):      # n = CSV-ийн мөрийн дугаар
            stats['нийт мөр'] += 1
            rel = (r.get('файл') or '').strip()
            old = (r.get('одоогийн_текст') or '').strip()
            new = (r.get('засвар') or '').strip()
            if not new: stats['засвар хоосон'] += 1; continue      # засвар хоосон бол алгасна
            if new == old: stats['засвар = одоогийн текст'] += 1; continue
            if not rel or not old:
                skipped.append(f'CSV-ийн {n}-р мөр дутуу (файл эсвэл одоогийн_текст хоосон), алгаслаа'); continue
            if new != old: by_file[rel].append((r.get('id') or str(n), old, new))
    print('CSV:', dict(stats), '| солих мөр:', sum(len(v) for v in by_file.values()))
    issues, done = [], 0
    for rel, items in by_file.items():
        p = root / rel
        if not p.exists(): issues.append((rel, '-', 'файл олдсонгүй')); continue
        txt = p.read_text(encoding='utf-8'); orig = txt
        for id_, old, new in sorted(items, key=lambda x: -len(x[1])):   # урт нь түрүүлж
            if sorted(PH.findall(old)) != sorted(PH.findall(new)):
                issues.append((rel, id_, '{placeholder} өөрчлөгдсөн, алгаслаа')); continue
            pat = re.compile(pattern(old)); n = len(pat.findall(txt))
            if n == 0: issues.append((rel, id_, 'олдсонгүй (аль хэдийн засагдсан эсвэл текст өөр)')); continue
            if n > 1 and not replace_all: issues.append((rel, id_, f'{n} удаа олдлоо, гараар шалгана уу (--all)')); continue
            txt = pat.sub(lambda m: new, txt); done += 1
        if write and txt != orig:
            shutil.copy(p, str(p) + '.bak'); p.write_text(txt, encoding='utf-8')
    print(('ЗАСЛАА' if write else 'ШАЛГАЛТ (бичээгүй)'), '- амжилттай:', done, ', асуудалтай:', len(issues))
    for i in issues: print(' ', *i)
    for m in skipped: print(' ', m)

if __name__ == '__main__':
    a = sys.argv[1:]; main(a[0], a[1], '--write' in a, '--all' in a)
