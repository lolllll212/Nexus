import sys

with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'r') as f:
    content = f.read()

# Find the EXTENDED_HANDLERS dict
start = content.find('EXTENDED_HANDLERS: dict[str, Any] = {')
print('Found EXTENDED_HANDLERS at:', start)

# Find the blender_inspect_blend entry
idx = content.find('"blender_inspect_blend": _blender_inspect_blend')
print('blender_inspect_blend at:', content.find('"blender_inspect_blend": _blender_inspect_blend'))

# Find the closing brace of the dict
brace_count = 0
ext_start = content.find('EXTENDED_HANDLERS: dict[str, Any] = {')
brace_count = 0
for i in range(ext_start, len(content)):
    if content[i] == '{':
        brace_count += 1
    elif content[i] == '}':
        brace_count -= 1
        if brace_count == 0:
            print('Dict ends at:', i)
            break