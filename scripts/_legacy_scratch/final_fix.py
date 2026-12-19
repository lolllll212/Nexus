import sys

with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'r') as f:
    lines = f.readlines()

# Find EXTENDED_HANDLERS dict start
ext_start = None
for i, line in enumerate(lines):
    if 'EXTENDED_HANDLERS: dict[str, Any] = {' in line:
        ext_start = i
        break

if ext_start is None:
    print("ERROR: Could not find EXTENDED_HANDLERS start")
    sys.exit(1)

print(f"EXTENDED_HANDLERS starts at line {ext_start + 1}")

# Find end of EXTENDED_HANDLERS dict
brace_count = 0
ext_end = None
for i in range(ext_start, len(lines)):
    line = lines[i]
    brace_count += line.count('{')
    brace_count -= line.count('}')
    if brace_count == 0 and i > ext_start:
        ext_end = i
        break

if ext_end is None:
    print("ERROR: Could not find end of EXTENDED_HANDLERS")
    sys.exit(1)

print(f"EXTENDED_HANDLERS ends at line {ext_end + 1}")

# Find end of _blender_inspect_blend function
blender_func_start = None
for i, line in enumerate(lines):
    if 'async def _blender_inspect_blend' in line:
        blender_func_start = i
        break

if blender_func_start is None:
    print("ERROR: Could not find _blender_inspect_blend")
    sys.exit(1)

brace_count = 0
in_function = False
blender_end = None
for i in range(blender_func_start, len(lines)):
    line = lines[i]
    brace_count += line.count('{')
    brace_count -= line.count('}')
    if '{' in line and not in_function:
        in_function = True
    if brace_count == 0 and in_function:
        blender_end = i + 1
        break

print(f"_blender_inspect_blend ends at line {blender_end}")

# Find EXTENDED_HANDLERS start
ext_start = None
for i, line in enumerate(lines):
    if 'EXTENDED_HANDLERS: dict[str, Any] = {' in line:
        ext_start = i
        break

# Find EXTENDED_HANDLERS end
ext_end = None
brace_count = 0
for i in range(ext_start, len(lines)):
    brace_count += lines[i].count('{')
    brace_count -= lines[i].count('}')
    if brace_count == 0 and i > ext_start:
        ext_end = i
        break

print(f"EXTENDED_HANDLERS: lines {ext_start + 1} to {ext_end + 1}")

# Find end of _blender_inspect_blend function
blender_func_start = None
for i, line in enumerate(lines):
    if 'async def _blender_inspect_blend' in line:
        blender_func_start = i
        break

brace_count = 0
in_function = False
blender_end = None
for i in range(blender_func_start, len(lines)):
    brace_count += lines[i].count('{')
    brace_count -= lines[i].count('}')
    if '{' in lines[i] and not in_function:
        in_function = True
    if brace_count == 0 and in_function:
        blender_end = i + 1
        break

print(f"_blender_inspect_blend ends at line {blender_end}")

# Find EXTENDED_HANDLERS dict start and end
ext_start = None
for i, line in enumerate(lines):
    if 'EXTENDED_HANDLERS: dict[str, Any] = {' in line:
        ext_start = i
        break

brace_count = 0
ext_end = None
for i in range(ext_start, len(lines)):
    brace_count += lines[i].count('{')
    brace_count -= lines[i].count('}')
    if brace_count == 0 and i > ext_start:
        ext_end = i
        break

print(f"EXTENDED_HANDLERS: lines {ext_start + 1} to {ext_end + 1}")

# Find _blender_inspect_blend function end
blender_func_start = None
for i, line in enumerate(lines):
    if 'async def _blender_inspect_blend' in line:
        blender_func_start = i
        break

brace_count = 0
in_func = False
blender_end = None
for i in range(blender_func_start, len(lines)):
    brace_count += lines[i].count('{')
    brace_count -= lines[i].count('}')
    if '{' in lines[i] and not in_func:
        in_func = True
    if brace_count == 0 and in_func:
        blender_end = i + 1
        break

print(f"_blender_inspect_blend ends at line {blender_end + 1}")

# Read new handlers
with open('handlers_to_add.py', 'r') as f:
    new_handlers = f.read()

# Build new lines
new_lines = []

# 1. Everything up to end of _blender_inspect_blend function
new_lines.extend(lines[:blender_end])

# 2. Add blank line and new handlers
new_lines.append('\n\n')
new_lines.extend(open('handlers_to_add.py').read().splitlines(keepends=True))
new_lines.append('\n\n')

# 3. EXTENDED_HANDLERS dict with new entries
# Find the original EXTENDED_HANDLERS dict lines
orig_dict_lines = lines[ext_start:ext_end+1]

# Find the line with 'blender_inspect_blend' in the dict
last_entry_idx = -1
for i, line in enumerate(lines[ext_start:ext_end+1]):
    if 'blender_inspect_blend' in line:
        last_entry_idx = i
        break

# Build new dict lines
new_dict_lines = lines[ext_start:ext_start+last_entry_idx+1] + [
    '    # Math Engine\n',
    '    "math_symbolic": _math_symbolic,\n',
    '    "math_numeric": _math_numeric,\n',
    '    "math_geometry": _math_geometry,\n',
    '    "math_theorem": _math_theorem,\n',
    '    "math_autodiff": _math_autodiff,\n',
    '    "math_optimize": _math_optimize,\n',
    '    # Physics Engine\n',
    '    "physics_classical": _physics_classical,\n',
    '    "physics_integrate": _physics_integrate,\n',
    '    "physics_rigid_body": _physics_rigid_body,\n',
    '    "physics_diff": _physics_diff,\n',
    '# Reasoning Engine\n',
    '"reasoning_logic": _reasoning_logic,\n',
    '"reasoning_probabilistic": _reasoning_probabilistic,\n',
    '"reasoning_causal": _reasoning_causal,\n',
    '"reasoning_symbolic": _reasoning_symbolic,\n',
] + lines[ext_start+ext_end:ext_end+1]  # closing brace and rest

# Build final lines
final_lines = []
final_lines.extend(lines[:blender_end])  # Up to end of _blender_inspect_blend
new_lines.append('\n\n')
with open('handlers_to_add.py', 'r') as f:
    new_lines.extend(f.read().splitlines(keepends=True))
new_lines.append('\n\n')
new_lines.extend(lines[blender_end:ext_start])  # Between blender end and EXTENDED_HANDLERS
new_lines.append('EXTENDED_HANDLERS: dict[str, Any] = {\n')
new_lines.extend(lines[ext_start+1:ext_start+1+last_entry_idx+1])  # Original entries up to last
new_lines.extend([
    '    # Math Engine\n',
    '    "math_symbolic": _math_symbolic,\n',
    '    "math_numeric": _math_numeric,\n',
    '    "math_geometry": _math_geometry,\n',
    '    "math_theorem": _math_theorem,\n',
    '    "math_autodiff": _math_autodiff,\n',
    '    "math_optimize": _math_optimize,\n',
    '    # Physics Engine\n',
    '    "physics_classical": _physics_classical,\n',
    '    "physics_integrate": _physics_integrate,\n',
    '    "physics_rigid_body": _physics_rigid_body,\n',
    '    "physics_diff": _physics_diff,\n',
    '    # Reasoning Engine\n',
    '    "reasoning_logic": _reasoning_logic,\n',
    '    "reasoning_probabilistic": _reasoning_probabilistic,\n',
    '    "reasoning_causal": _reasoning_causal,\n',
    '    "reasoning_symbolic": _reasoning_symbolic,\n',
])
new_lines.extend(lines[ext_start+last_entry_idx+1:ext_end+1])  # Closing brace and rest
new_lines.extend(lines[ext_end+1:])  # Rest of file

# Write the new file
with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'w') as f:
    f.writelines(new_lines)

print('Done!')