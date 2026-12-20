import sys

with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'r') as f:
    content = f.read()

# Find EXTENDED_HANDLERS dict start
ext_start = content.find('EXTENDED_HANDLERS: dict[str, Any] = {')
if ext_start == -1:
    print("ERROR: Could not find EXTENDED_HANDLERS start")
    sys.exit(1)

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

print(f"EXTENDED_HANDLERS: start={ext_start}, end={ext_end}")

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

# Read new handlers content
with open('handlers_to_add.py', 'r') as f:
    new_handlers = f.read()

# Find position to insert new handlers: after _blender_inspect_blend function ends, before EXTENDED_HANDLERS
# The EXTENDED_HANDLERS dict starts at ext_start
# We need to insert new handlers between the end of _blender_inspect_blend and EXTENDED_HANDLERS

# Find the position right after _blender_inspect_blend ends and before EXTENDED_HANDLERS
# The EXTENDED_HANDLERS starts at ext_start
# The _blender_inspect_blend function ends at blender_end
# There might be blank lines and comments between them

# Read the new handlers content
with open('handlers_to_add.py', 'r') as f:
    new_handlers = f.read()

# Build new content:
# 1. Everything up to end of _blender_inspect_blend function
# 2. New handler functions
# 3. EXTENDED_HANDLERS dict with new entries
# 4. Rest of file after EXTENDED_HANDLERS

# Find the exact position where EXTENDED_HANDLERS dict starts
ext_start = content.find('EXTENDED_HANDLERS: dict[str, Any] = {')
if ext_start == -1:
    print("ERROR: Could not find EXTENDED_HANDLERS start")
    sys.exit(1)

# Find end of _blender_inspect_blend function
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

print(f"_blender_inspect_blend ends at position {blender_end}")

# Find EXTENDED_HANDLERS dict end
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

# Read new handlers
with open('handlers_to_add.py', 'r') as f:
    new_handlers = f.read()

# Build new content:
# 1. Content up to end of _blender_inspect_blend function
# 2. New handler functions
# 3. EXTENDED_HANDLERS dict with new entries
# 4. Rest of file after EXTENDED_HANDLERS

part1 = content[:blender_end]
part2 = '\n\n' + open('handlers_to_add.py', 'r').read() + '\n\n'
part3 = content[blender_end:content.find('EXTENDED_HANDLERS: dict[str, Any] = {')]
part4 = content[content.find('EXTENDED_HANDLERS: dict[str, Any] = {'):]

# Find the closing brace of EXTENDED_HANDLERS
ext_end = content.find('}', content.find('EXTENDED_HANDLERS: dict[str, Any] = {'))
brace_count = 0
ext_end = -1
for i in range(content.find('EXTENDED_HANDLERS: dict[str, Any] = {'), len(content)):
    if content[i] == '{':
        brace_count += 1
    elif content[i] == '}':
        brace_count -= 1
        if brace_count == 0:
            ext_end = i + 1
            break

# Read new entries
new_entries = '''    # Math Engine
    "math_symbolic": _math_symbolic,
    "math_numeric": _math_numeric,
    "math_geometry": _math_geometry,
    "math_theorem": _math_theorem,
    "math_autodiff": _math_autodiff,
    "math_optimize": _math_optimize,
    # Physics Engine
    "physics_classical": _physics_classical,
    "physics_integrate": _physics_integrate,
    "physics_rigid_body": _physics_rigid_body,
    "physics_diff": _physics_diff,
    # Reasoning Engine
    "reasoning_logic": _reasoning_logic,
    "reasoning_probabilistic": _reasoning_probabilistic,
    "reasoning_causal": _reasoning_causal,
    "reasoning_symbolic": _reasoning_symbolic,'''

# Find the closing brace of EXTENDED_HANDLERS
ext_end = content.find('}', content.find('EXTENDED_HANDLERS: dict[str, Any] = {'))
brace_count = 0
ext_end = -1
for i in range(content.find('EXTENDED_HANDLERS: dict[str, Any] = {'), len(content)):
    if content[i] == '{':
        brace_count += 1
    elif content[i] == '}':
        brace_count -= 1
        if brace_count == 0:
            ext_end = i + 1
            break

# Insert new entries before the closing brace
dict_content = content[content.find('EXTENDED_HANDLERS: dict[str, Any] = {')+len('EXTENDED_HANDLERS: dict[str, Any] = {'):ext_end-1]
# Find last entry before closing brace
lines = content[content.find('EXTENDED_HANDLERS: dict[str, Any] = {'):ext_end].split('\n')
for i, line in enumerate(lines):
    if 'blender_inspect_blend' in line:
        last_entry_idx = i
        break

# Insert new entries after the last entry
new_lines = lines[:last_entry_idx+1] + ['    # Math Engine', '    "math_symbolic": _math_symbolic,', ...] + lines[last_entry_idx+1:]

# This is getting too complex. Let me just write the complete fixed file.