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

# Read new handlers
with open('handlers_to_add.py', 'r') as f:
    new_handlers = f.read()

# Build new content:
# 1. Everything up to end of _blender_inspect_blend function
# 2. New handler functions
# 3. EXTENDED_HANDLERS dict with new entries
# 4. Rest of file after EXTENDED_HANDLERS

part1 = content[:blender_end]
part2 = '\n\n' + new_handlers + '\n\n'
part3 = content[blender_end:]

# Now modify part3 to add new entries to EXTENDED_HANDLERS dict
# Find EXTENDED_HANDLERS in part3
ext_start_rel = part3.find('EXTENDED_HANDLERS: dict[str, Any] = {')
if ext_start_rel == -1:
    # EXTENDED_HANDLERS might not be in part3, it might be right after blender_end
    ext_start_rel = part3.find('EXTENDED_HANDLERS: dict[str, Any] = {')
    if ext_start_rel == -1:
        print("ERROR: Could not find EXTENDED_HANDLERS in part3")
        sys.exit(1)

# Find end of EXTENDED_HANDLERS dict in part3
brace_count = 0
ext_end_rel = -1
for i in range(ext_start_rel, len(part3)):
    if part3[i] == '{':
        brace_count += 1
    elif part3[i] == '}':
        brace_count -= 1
        if brace_count == 0:
            ext_end_rel = i + 1
            break

if ext_end_rel == -1:
    print("ERROR: Could not find end of EXTENDED_HANDLERS in part3")
    sys.exit(1)

# Find the line with 'blender_inspect_blend' in the dict
dict_content = part3[ext_start_rel:ext_end_rel]
lines = dict_content.split('\n')
last_entry_idx = -1
for i, line in enumerate(lines):
    if 'blender_inspect_blend' in line:
        last_entry_idx = i
        break

if last_entry_idx == -1:
    print("ERROR: Could not find blender_inspect_blend in dict")
    sys.exit(1)

# Insert new entries after the last entry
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

# Insert new entries after the last entry
new_dict_lines = lines[:last_entry_idx+1] + [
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
] + lines[last_entry_idx+1:]

# Rebuild dict_content
new_dict_content = '\n'.join(new_dict_lines)

# Rebuild part3
new_part3 = part3[:ext_start_rel] + new_dict_content + part3[ext_end_rel:]

# Combine all parts
new_content = part1 + part2 + new_part3

# Write the new file
with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'w') as f:
    f.write(new_content)

print("Done!")