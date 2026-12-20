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
    brace_count += lines[i].count('{')
    brace_count -= lines[i].count('}')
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
    brace_count += lines[i].count('{')
    brace_count -= lines[i].count('}')
    if '{' in lines[i] and not in_function:
        in_function = True
    if brace_count == 0 and in_function:
        blender_end = i + 1
        break

print(f"_blender_inspect_blend ends at line {blender_end + 1}")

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

# Find the line with 'blender_inspect_blend' in the dict
last_entry_idx = -1
for i in range(ext_start, ext_end + 1):
    if 'blender_inspect_blend' in lines[i]:
        last_entry_idx = i - ext_start  # relative to ext_start
        break

print(f"Last entry (blender_inspect_blend) at relative line {last_entry_idx}")

# Read new handlers
with open('handlers_to_add.py', 'r') as f:
    new_handlers = f.read()

# Find _blender_inspect_blend function end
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

print(f"_blender_inspect_blend ends at line {blender_end + 1}")

# Find EXTENDED_HANDLERS dict start
ext_start = None
for i, line in enumerate(lines):
    if 'EXTENDED_HANDLERS: dict[str, Any] = {' in line:
        ext_start = i
        break

# Find EXTENDED_HANDLERS dict end
brace_count = 0
ext_end = None
for i in range(ext_start, len(lines)):
    brace_count += lines[i].count('{')
    brace_count -= lines[i].count('}')
    if brace_count == 0 and i > ext_start:
        ext_end = i
        break

print(f"EXTENDED_HANDLERS: lines {ext_start + 1} to {ext_end + 1}")

# Find the line with 'blender_inspect_blend' in the dict
last_entry_idx = -1
for i in range(ext_start, ext_end + 1):
    if 'blender_inspect_blend' in lines[i]:
        last_entry_idx = i - ext_start  # relative to ext_start
        break

print(f"Last entry (blender_inspect_blend) at relative line {last_entry_idx}")

# Read new handlers
with open('handlers_to_add.py', 'r') as f:
    new_handlers = f.read()

# Find _blender_inspect_blend function end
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

print(f"_blender_inspect_blend ends at line {blender_end + 1}")

# Find EXTENDED_HANDLERS dict start
ext_start = None
for i, line in enumerate(lines):
    if 'EXTENDED_HANDLERS: dict[str, Any] = {' in line:
        ext_start = i
        break

# Find EXTENDED_HANDLERS dict end
brace_count = 0
ext_end = None
for i in range(ext_start, len(lines)):
    brace_count += lines[i].count('{')
    brace_count -= lines[i].count('}')
    if brace_count == 0 and i > ext_start:
        ext_end = i
        break

print(f"EXTENDED_HANDLERS: lines {ext_start + 1} to {ext_end + 1}")

# Find the line with 'blender_inspect_blend' in the dict
last_entry_idx = -1
for i in range(ext_start, ext_end + 1):
    if 'blender_inspect_blend' in lines[i]:
        last_entry_idx = i - ext_start  # relative to ext_start
        break

print(f"Last entry (blender_inspect_blend) at relative line {last_entry_idx}")

# Read new handlers
with open('handlers_to_add.py', 'r') as f:
    new_handlers = f.read()

# Find _blender_inspect_blend function end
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

print(f"_blender_inspect_blend ends at line {blender_end + 1}")

# Find EXTENDED_HANDLERS dict start
ext_start = None
for i, line in enumerate(lines):
    if 'EXTENDED_HANDLERS: dict[str, Any] = {' in line:
        ext_start = i
        break

# Find EXTENDED_HANDLERS dict end
brace_count = 0
ext_end = None
for i in range(ext_start, len(lines)):
    brace_count += lines[i].count('{')
    brace_count -= lines[i].count('}')
    if brace_count == 0 and i > ext_start:
        ext_end = i
        break

print(f"EXTENDED_HANDLERS: lines {ext_start + 1} to {ext_end + 1}")

# Find the line with 'blender_inspect_blend' in the dict
last_entry_idx = -1
for i in range(ext_start, ext_end + 1):
    if 'blender_inspect_blend' in lines[i]:
        last_entry_idx = i - ext_start  # relative to ext_start
        break

print(f"Last entry (blender_inspect_blend) at relative line {last_entry_idx}")

# Read new handlers
with open('handlers_to_add.py', 'r') as f:
    new_handlers = f.read()

# Find _blender_inspect_blend function end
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

print(f"_blender_inspect_blend ends at line {blender_end + 1}")

# Find EXTENDED_HANDLERS dict start
ext_start = None
for i, line in enumerate(lines):
    if 'EXTENDED_HANDLERS: dict[str, Any] = {' in line:
        ext_start = i
        break

# Find EXTENDED_HANDLERS dict end
brace_count = 0
ext_end = None
for i in range(ext_start, len(lines)):
    brace_count += lines[i].count('{')
    brace_count -= lines[i].count('}')
    if brace_count == 0 and i > ext_start:
        ext_end = i
        break

print(f"EXTENDED_HANDLERS: lines {ext_start + 1} to {ext_end + 1}")

# Find the line with 'blender_inspect_blend' in the dict
last_entry_idx = -1
for i in range(ext_start, ext_end + 1):
    if 'blender_inspect_blend' in lines[i]:
        last_entry_idx = i - ext_start  # relative to ext_start
        break

print(f"Last entry (blender_inspect_blend) at relative line {last_entry_idx}")

# Read new handlers
with open('handlers_to_add.py', 'r') as f:
    new_handlers = f.read()

# Build final lines
final_lines = []

# 1. Everything up to end of _blender_inspect_blend function
# Find _blender_inspect_blend function end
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

print(f"_blender_inspect_blend ends at line {blender_end + 1}")

# Build final lines
final_lines = []

# 1. Everything up to end of _blender_inspect_blend function
final_lines.extend(lines[:blender_end])

# 2. Add blank line and new handlers
final_lines.append('\n\n')
with open('handlers_to_add.py', 'r') as f:
    final_lines.append(f.read())
final_lines.append('\n\n')

# 3. Everything from end of _blender_inspect_blend to EXTENDED_HANDLERS start
# Find EXTENDED_HANDLERS start
ext_start_idx = None
for i, line in enumerate(lines):
    if 'EXTENDED_HANDLERS: dict[str, Any] = {' in line:
        ext_start_idx = i
        break

final_lines.extend(lines[blender_end:ext_start_idx])

# 4. EXTENDED_HANDLERS dict with new entries
# Find EXTENDED_HANDLERS start
ext_start_idx = None
for i, line in enumerate(lines):
    if 'EXTENDED_HANDLERS: dict[str, Any] = {' in line:
        ext_start_idx = i
        break

# Find end of EXTENDED_HANDLERS dict
brace_count = 0
ext_end_idx = None
for i in range(ext_start_idx, len(lines)):
    brace_count += lines[i].count('{')
    brace_count -= lines[i].count('}')
    if brace_count == 0 and i > ext_start_idx:
        ext_end_idx = i
        break

# Find last entry before closing brace
dict_lines = lines[ext_start_idx:ext_end_idx+1]
last_entry_idx = -1
for i, line in enumerate(lines[ext_start_idx:ext_end_idx+1]):
    if 'blender_inspect_blend' in line:
        last_idx = i
        break

# Build new dict lines
new_dict_lines = lines[ext_start_idx:ext_start_idx+last_idx+1] + [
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
] + lines[ext_start_idx+ext_end_idx:ext_end_idx+1]

# Build final lines
final_lines = []
final_lines.extend(lines[:blender_end])
final_lines.append('\n\n')
with open('handlers_to_add.py', 'r') as f:
    final_lines.append(f.read())
final_lines.append('\n\n')
final_lines.extend(lines[blender_end:lines.index('EXTENDED_HANDLERS: dict[str, Any] = {')])
final_lines.append('EXTENDED_HANDLERS: dict[str, Any] = {\n')
final_lines.extend(lines[ext_start_idx+1:ext_start_idx+1+60])  # Original entries up to blender_inspect_blend
final_lines.extend([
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
])
final_lines.extend(lines[ext_start_idx+ext_end_idx:ext_end_idx+1])
final_lines.extend(lines[ext_end_idx+1:])

# Write the new file
with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'w') as f:
    f.writelines(lines)

print('Done!')