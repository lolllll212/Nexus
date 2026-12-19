import sys

with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'r') as f:
    content = f.read()

# Find EXTENDED_HANDLERS dict start
ext_start = content.find('EXTENDED_HANDLERS: dict[str, Any] = {')
if ext_start == -1:
    print("ERROR: Could not find EXTENDED_HANDLERS start")
    sys.exit(1)

print(f"EXTENDED_HANDLERS starts at: {ext_start}")

# Find end of EXTENDED_HANDLERS dict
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

if ext_end == -1:
    print("ERROR: Could not find end of EXTENDED_HANDLERS")
    sys.exit(1)

print(f"EXTENDED_HANDLERS ends at: {ext_end}")

# Find end of _blender_inspect_blend function
blender_func_start = content.find('async def _blender_inspect_blend')
if blender_func_start == -1:
    print("ERROR: Could not find _blender_inspect_blend")
    sys.exit(1)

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

print(f"_blender_inspect_blend ends at position {blender_end}")

# Find EXTENDED_HANDLERS dict start and end
ext_start = content.find('EXTENDED_HANDLERS: dict[str, Any] = {')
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

print(f"EXTENDED_HANDLERS: {ext_start} to {ext_end}")

# Find the line with 'blender_inspect_blend' in the dict
last_entry_idx = -1
for i in range(ext_start, ext_end + 1):
    if 'blender_inspect_blend' in content[i:ext_end]:
        # Find exact position
        pos = content.find('blender_inspect_blend', ext_start)
        if pos != -1:
            last_entry_idx = pos
            break

print(f"blender_inspect_blend in dict at position {last_entry_idx}")

# Read new handlers content
with open('handlers_to_add.py', 'r') as f:
    new_handlers = f.read()

# Build new content:
# 1. Everything up to end of _blender_inspect_blend function
# 2. New handler functions
# 3. EXTENDED_HANDLERS dict with new entries
# 4. Rest of file after EXTENDED_HANDLERS

# Find the EXTENDED_HANDLERS dict start line in the content
ext_start = content.find('EXTENDED_HANDLERS: dict[str, Any] = {')
ext_end_pos = content.find('}\n', content.find('EXTENDED_HANDLERS: dict[str, Any] = {'))
# Find actual end with brace counting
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

# Find the blender_inspect_blend in dict
blender_in_dict = content.find('"blender_inspect_blend": _blender_inspect_blend', ext_start)
print(f"blender in dict at: {blender_in_dict}")

# Build new content:
# 1. Everything up to end of _blender_inspect_blend function
# 2. New handler functions
# 3. EXTENDED_HANDLERS dict with new entries
# 4. Rest of file

# Find the end of _blender_inspect_blend function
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

# Find EXTENDED_HANDLERS start
ext_start = content.find('EXTENDED_HANDLERS: dict[str, Any] = {')
ext_end = content.find('}\n', content.find('EXTENDED_HANDLERS: dict[str, Any] = {'))
# Find actual end with brace counting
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

# Find blender_inspect_blend in dict
blender_in_dict = content.find('"blender_inspect_blend": _blender_inspect_blend', ext_start)
dict_content = content[ext_start:ext_end]
blender_rel = dict_content.find('"blender_inspect_blend": _blender_inspect_blend')

# Read new handlers
with open('handlers_to_add.py', 'r') as f:
    new_handlers = f.read()

# Build new content:
# 1. Up to end of _blender_inspect_blend function
# 2. New handlers
# 3. EXTENDED_HANDLERS with new entries
# 4. Rest of file

# Find the exact position of the closing brace of EXTENDED_HANDLERS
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

# Find the line with blender_inspect_blend in the dict
dict_content = content[ext_start:ext_end]
lines = dict_content.split('\n')
last_entry_idx = -1
for i, line in enumerate(lines):
    if 'blender_inspect_blend' in line:
        last_idx = i
        break

print(f"Last entry at line {last_idx}")

# Build new dict content
new_dict_lines = lines[:last_idx+1] + [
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

new_dict_content = '\n'.join(new_dict_lines)

# Build final content
new_content = (
    content[:blender_end] + 
    '\n\n' + open('handlers_to_add.py').read() + '\n\n' +
    content[blender_end:ext_start] +
    new_dict_content +
    content[ext_end:]
)

with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'w') as f:
    f.write(new_content)

print('Done!')