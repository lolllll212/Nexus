import sys

with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'r') as f:
    content = f.read()

# Find EXTENDED_HANDLERS dict start
ext_start = content.find('EXTENDED_HANDLERS: dict[str, Any] = {')
print('EXTENDED_HANDLERS starts at:', ext_start)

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
        if brace_count == 0 and in_function:
            blender_end = i + 1
            break

print('_blender_inspect_blend ends at:', blender_end)

# Find blender_inspect_blend in dict
blender_pos = content.find('"blender_inspect_blend": _blender_inspect_blend', ext_start)
print('blender_inspect_blend in dict at:', blender_pos)

# Read new handlers
with open('handlers_to_add.py', 'r') as f:
    new_handlers = f.read()

# Build new content
# 1. Everything up to end of _blender_inspect_blend function
# 2. New handler functions
# 3. EXTENDED_HANDLERS dict with new entries
# 4. Rest of file after EXTENDED_HANDLERS

# Find EXTENDED_HANDLERS start
ext_start = content.find('EXTENDED_HANDLERS: dict[str, Any] = {')

# Build new content
new_content = (
    content[:blender_end] +           # 1. Up to end of _blender_inspect_blend
    '\n\n' + open('handlers_to_add.py').read() + '\n\n' +  # New handlers
    content[blender_end:content.find('EXTENDED_HANDLERS: dict[str, Any] = {')] +  # Between blender and EXTENDED_HANDLERS
    content[content.find('EXTENDED_HANDLERS: dict[str, Any] = {'):]  # From EXTENDED_HANDLERS onwards
)

# Now modify the EXTENDED_HANDLERS dict to add new entries
# Find the dict content
dict_start = new_content.find('EXTENDED_HANDLERS: dict[str, Any] = {')
brace_count = 0
dict_end = -1
for i in range(dict_start, len(new_content)):
    if new_content[i] == '{':
        brace_count += 1
    elif new_content[i] == '}':
        brace_count -= 1
        if brace_count == 0:
            dict_end = i + 1
            break

# Find blender_inspect_blend in dict
dict_content = new_content[dict_start:dict_end]
blender_pos = dict_content.find('"blender_inspect_blend": _blender_inspect_blend')
if blender_pos == -1:
    print("ERROR: blender_inspect_blend not found in dict")
    sys.exit(1)

# Find the line with blender_inspect_blend
lines = new_content[dict_start:dict_end].split('\n')
last_entry_idx = -1
for i, line in enumerate(lines):
    if 'blender_inspect_blend' in line:
        last_idx = i
        break

print(f"Last entry at line {last_idx}")

# Insert new entries after the last entry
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

# Rebuild dict content
new_dict_content = '\n'.join(new_lines)

# Build final content
final_content = (
    new_content[:dict_start] + 
    new_dict_content + 
    new_content[dict_end:]
)

with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'w') as f:
    f.write(final_content)

print('Done!')