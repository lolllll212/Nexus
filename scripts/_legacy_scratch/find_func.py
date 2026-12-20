with open('frontend/chat.html.backup', 'r', encoding='utf-8') as f:
    content = f.read()

# Find the function start
start = content.find('async function ask(text) {')
print(f'Start: {start}')

# Find the end by counting braces
brace_count = 0
in_string = False
string_char = None
escaped = False
end = start

for i, ch in enumerate(content[start:], start=start):
    if escaped:
        escaped = False
        continue
    if ch == '\\':
        escaped = True
        continue
    if ch in ('"', "'") and not in_string:
        in_string = True
        string_char = ch
    elif ch == string_char and not escaped:
        in_string = False
        string_char = None
    if not in_string:
        if ch == '{':
            brace_count += 1
        elif ch == '}':
            brace_count -= 1
            if brace_count == 0:
                end = i + 1
                break

print(f'End: {end}')
print(f'Length: {end - start}')

# Extract the function
func = content[start:end]
print('First 200 chars:', func[:200])
print('Last 200 chars:', func[-200:])

# Save the function for replacement
with open('old_ask_func.txt', 'w', encoding='utf-8') as f:
    f.write(content[start:end])
    
print('Saved old function to old_ask_func.txt')