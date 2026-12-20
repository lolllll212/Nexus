import sys

with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'r') as f:
    content = f.read()

# Find key positions
ext_start = content.find('EXTENDED_HANDLERS: dict[str, Any] = {')
print('ext_start:', ext_start)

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

# Find _blender_inspect_blend function end
blender_start = content.find('async def _blender_inspect_blend')
brace_count = 0
in_func = False
blender_end = -1
for i in range(blender_start, len(content)):
    if content[i] == '{':
        if not in_function:
            in_function = True
        brace_count += 1
    elif content[i] == '}':
        brace_count -= 1
        if brace_count == 0 and in_function:
            blender_end = i + 1
            break
    if content[i] == '{':
        in_function = True

print('blender ends at:', blender_end)

# Find blender_inspect_blend in dict
blender_in_dict = content.find('"blender_inspect_blend": _blender_inspect_blend', ext_start)
print('blender in dict at:', blender_in_dict)

# Read new handlers
with open('handlers_to_add.py', 'r') as f:
    new_handlers = f.read()

# Build new content
# 1. Up to end of _blender_inspect_blend function
part1 = content[:478740]  # blender_end = 478740

# 2. New handlers
part2 = '\n\n' + open('handlers_to_add.py').read() + '\n\n'

# 3. Content between blender_end and EXTENDED_HANDLERS start
part3 = content[478740:480497]  # blender_end to ext_start

# 4. EXTENDED_HANDLERS dict with new entries
# Find the dict content
dict_start = content.find('EXTENDED_HANDLERS: dict[str, Any] = {')
dict_content = content[480497:482743]  # start to end of dict

# Split into lines
lines = content[480497:482743].split('\n')

# Find line with blender_inspect_blend
last_idx = -1
for i, line in enumerate(lines):
    if 'blender_inspect_blend' in line:
        last_idx = i
        break

print(f"Last entry at line {last_idx}")

# Build new dict lines
new_lines = lines[:last_idx+1] + [
    '    # Math Engine',
    '    "math_symbolic": _math_symbolic,',
    '    "math_numeric": _math_numeric,',
    '    "math_geometry": _math_geometry,',
    '    "math_theorem": _math_theorem,',
    '    "math_autodiff": _math_autodiff,',
    '    "math_optimize": _math_optimize,',
    '    # Physics Engine',
    '    "physics_classical": _physics_classical,',
    '    "physics_integrate": _physics_integrate,',
    '    "physics_rigid_body": _physics_rigid_body,',
    '    "physics_diff": _physics_diff,',
    '# Reasoning Engine',
    '"reasoning_logic": _reasoning_logic,',
    '"reasoning_probabilistic": _reasoning_probabilistic,',
    '"reasoning_causal": _reasoning_causal,',
    '"reasoning_symbolic": _reasoning_symbolic,',
] + lines[last_idx+1:]

new_dict = '\n'.join(new_dict_lines)

# Build final content
final_content = (
    content[:478740] +  # Up to end of _blender_inspect_blend
    '\n\n' + open('handlers_to_add.py').read() + '\n\n' +
    content[478740:480497] +  # Between blender end and EXTENDED_HANDLERS
    'EXTENDED_HANDLERS: dict[str, Any] = {\n' +
    '\n'.join(new_lines) +
    content[482743:]  # Rest of file after dict
)

with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'w') as f:
    f.write(final_content)

print('Done!')