import re, json
html = open('/tmp/nf.html', encoding='utf-8').read()

# 1) All episode entries: number, title, runtime, synopsis
eps = re.findall(r'"videoId":(\d+),"number":(\d+),"runtimeSec":(\d+),"shortSynopsis":"((?:[^"\\]|\\.)*)","title":"((?:[^"\\]|\\.)*)"', html)
print('episodes found:', len(eps))
for vid, num, rt, syn, title in eps:
    t = title.encode().decode('unicode_escape') if '\\x' in title or '\\u' in title else title
    s = syn.encode().decode('unicode_escape') if '\\x' in syn or '\\u' in syn else syn
    print(num, '|', t, '|', int(rt)//60, 'min |', s[:110])

print()
print('=== maturity / rating strings ===')
for m in re.finditer(r'(TV-[A-Z]+|PG-?\d*|16\+|18\+|U/A\s*\d+\+|A\b)', html):
    print(m.start(), m.group(0))

print()
print('=== year / release info ===')
for pat in [r'"year":\d+', r'"releaseYear":\d+', r'"releaseDate":"[^"]*"', r'"copyright":"[^"]*"', r'"availabilityDate":"[^"]*"']:
    print(pat, re.findall(pat, html)[:5])
