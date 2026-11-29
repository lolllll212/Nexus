import sys

with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'r') as f:
    content = f.read()

# Find EXTENDED_HANDLERS dict start
ext_start = content.find('EXTENDED_HANDLERS: dict[str, Any] = {')
if ext_start == -1:
    print("ERROR: Could not find EXTENDED_HANDLERS start")
    sys.exit(1)

# Find the end of EXTENDED_HANDLERS dict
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
blender_end_pos = -1
for i in range(blender_func_start, len(content)):
    if content[i] == '{':
        if not in_function:
            in_function = True
        brace_count += 1
    elif content[i] == '}':
        brace_count -= 1
        if brace_count == 0 and in_function:
            blender_end_pos = i + 1
            break

print(f"_blender_inspect_blend ends at position {blender_end_pos}")

# Read new handlers content
with open('handlers_content.py', 'r') as f:
    new_handlers = f.read()

# Build new content:
# 1. Everything before EXTENDED_HANDLERS dict
# 2. New handler functions
# 3. EXTENDED_HANDLERS dict with new entries
# 4. Rest of file after EXTENDED_HANDLERS

# Part 1: Everything up to EXTENDED_HANDLERS start
part1 = content[:ext_start]

# Part 2: New handler functions (from handlers_content.py)
with open('handlers_content.py', 'r') as f:
    new_handlers = f.read()

# Part 3: EXTENDED_HANDLERS dict with new entries
# Find the original EXTENDED_HANDLERS dict content
orig_dict = content[ext_start:ext_end]

# Add new entries before the closing brace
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

# Insert new entries before the closing brace of the dict
# The original dict ends with '}\n' at ext_end
# We need to insert before the last '}\n'
dict_content = content[ext_start:ext_end]
# Remove the last '}\n' and add new entries
dict_content = dict_content[:-2] + ',\n' + new_entries + '\n}'

# Build new content
new_content = content[:ext_start] + 'EXTENDED_HANDLERS: dict[str, Any] = {\n' + dict_content

# But we also need to insert the new handler functions before the EXTENDED_HANDLERS dict
# The handlers should be inserted before the EXTENDED_HANDLERS dict starts
# The EXTENDED_HANDLERS dict starts at ext_start
# We need to insert the new handlers between the end of _blender_inspect_blend and EXTENDED_HANDLERS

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

print(f"_blender_inspect_blend ends at position {blender_end}")

# Build final content:
# 1. Content up to blender_end (end of _blender_inspect_blend)
# 2. New handler functions
# 3. EXTENDED_HANDLERS dict with new entries
# 4. Rest of file after EXTENDED_HANDLERS

part1 = content[:blender_end_pos]
part2 = new_handlers  # from handlers_content.py
part3 = content[ext_start:ext_end]  # original EXTENDED_HANDLERS dict
part4 = content[ext_end:]  # rest of file

# Modify part3 to add new entries
# Find the last entry before closing brace
dict_lines = part3.split('\n')
# Find the line with 'blender_inspect_blend'
for i, line in enumerate(dict_lines):
    if 'blender_inspect_blend' in line:
        # Insert after this line
        dict_lines.insert(i+1, '''    # Math Engine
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
    "reasoning_symbolic": _reasoning_symbolic,''')
        break

new_dict = '\n'.join(dict_lines)

final_content = content[:blender_end_pos] + '\n\n' + new_handlers + '\n\n' + new_dict + content[ext_end:]

with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'w') as f:
    f.write(final_content)

print('Done!')