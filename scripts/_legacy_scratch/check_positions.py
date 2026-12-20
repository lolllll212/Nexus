import sys

with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'r') as f:
    content = f.read()

# Find EXTENDED_HANDLERS dict start
ext_start = content.find('EXTENDED_HANDLERS: dict[str, Any] = {')
print('EXTENDED_HANDLERS starts at:', ext_start)

# Find blender_inspect_blend in dict
idx = content.find('"blender_inspect_blend": _blender_inspect_blend', ext_start)
print('blender_inspect_blend at:', idx)

# Find dict end
brace_count = 0
ext_end = -1
for i in range(ext_start, len(content)):
    if content[i] == '{':
        brace_count += 1
    elif content[i] == '}':
        brace_count -= 1
        if brace_count == 0:
            ext_end = i + 1
            break

print('Dict ends at:', ext_end)

# Find blender_inspect_blend function end
blender_func_start = content.find('async def _blender_inspect_blend')
brace_count = 0
in_function = False
blender_end = -1
for i in range(blender_func_start, len(content)):
    if content[i] == '{':
        if not in_function:
            in_function = True
        brace_count += 1
    elif content[i] == '}':
        brace_count -= 1
        if brace_count == 0:
            blender_end = i + 1
            break

print('_blender_inspect_blend ends at:', blender_end)
print('EXH start:', content.find('EXTENDED_HANDLERS: dict[str, Any] = {'))