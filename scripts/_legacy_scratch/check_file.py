import sys

with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'r') as f:
    content = f.read()

# Find EXTENDED_HANDLERS dict start
start = content.find('EXTENDED_HANDLERS: dict[str, Any] = {')
print('Start:', start)

# Find blender_inspect_blend in dict
idx = content.find('"blender_inspect_blend": _blender_inspect_blend', start)
print('blender in dict:', idx)

# Find end of dict
brace_count = 0
end = -1
for i in range(start, len(content)):
    if content[i] == '{':
        brace_count += 1
    elif content[i] == '}':
        brace_count -= 1
        if brace_count == 0:
            print('Dict ends at:', i)
            break

# Find _blender_inspect_blend function end
blender_start = content.find('async def _blender_inspect_blend')
print('blender func start:', blender_start)

brace_count = 0
in_function = False
for i in range(blender_start, len(content)):
    if content[i] == '{':
        if not in_function:
            in_function = True
        brace_count += 1
    elif content[i] == '}':
        brace_count -= 1
        if brace_count == 0 and in_function:
            print('Function ends at:', i+1)
            break
    if content[i] == '{':
        in_function = True