with open('frontend/chat.html.backup', 'r', encoding='utf-8') as f:
    content = f.read()

with open('old_ask_func.txt', 'r', encoding='utf-8') as f:
    old_func = f.read()

with open('frontend/chat_new_ask.js', 'r', encoding='utf-8') as f:
    new_func = f.read()

print(f'Old func length: {len(old_func)}')
print(f'New func length: {len(new_func)}')

if old_func in content:
    print('Old function found in content')
    new_content = content.replace(old_func, new_func)
    with open('frontend/chat.html', 'w', encoding='utf-8') as f:
        f.write(new_content)
    print('Replacement successful')
else:
    print('Old function NOT found in content')
    # Try to find it
    idx = content.find('async function ask(text)')
    if idx >= 0:
        print(f'Found at index {idx}')
        print(content[idx:idx+200])
    else:
        print('Function not found at all')