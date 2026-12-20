import re
html = open('/tmp/nf.html', encoding='utf-8').read()
pats = [r'"ratingContent":"[^"]*"', r'"maturityLevel":\d+', r'"rating":"[^"]*"', r'"maturityRating":"[^"]*"', r'"advisory":"[^"]*"', r'"contentAdvisory":"[^"]*"']
for pat in pats:
    print(pat, re.findall(pat, html)[:5])
print('=== maturity block ===')
i = html.find('maturityDetails')
print(html[i-500:i+600])
print('=== season 2 episodes ===')
j = html.find('81747871')
print(html[j-200:j+3000])
