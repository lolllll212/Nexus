import sys

with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'r') as f:
    lines = f.readlines()

# Find the line with 'EXTENDED_HANDLERS: dict[str, Any] = {'
ext_start = None
for i, line in enumerate(lines):
    if 'EXTENDED_HANDLERS: dict[str, Any] = {' in line:
        ext_start = i
        break

print(f'EXTENDED_HANDLERS starts at line {ext_start + 1}')

# Find the closing brace of EXTENDED_HANDLERS
ext_end = None
brace_count = 0
for i in range(ext_start, len(lines)):
    line = lines[i]
    brace_count += line.count('{')
    brace_count -= line.count('}')
    if brace_count == 0 and i > ext_start:
        ext_end = i
        break

print(f'EXTENDED_HANDLERS ends at line {ext_end + 1}')

# Find the line where _blender_inspect_blend function ends
blender_end = None
for i, line in enumerate(lines):
    if 'async def _blender_inspect_blend' in line:
        # Find the end of this function
        brace_count = 0
        for j in range(i, len(lines)):
            brace_count += lines[j].count('{')
            brace_count -= lines[j].count('}')
            if brace_count == 0 and j > i:
                blender_end = j
                break
        break

print(f'_blender_inspect_blend ends at line {blender_end + 1}')

# Read the new handlers from handlers_content.py
with open('handlers_content.py', 'r') as f:
    new_handlers = f.read()

# Insert new handler functions before EXTENDED_HANDLERS (before line ext_start)
lines[ext_start:ext_start] = [new_handlers]

# Update ext_end since we added lines
ext_end += len(new_handlers.split('\n'))

# Add new entries to EXTENDED_HANDLERS dict before the closing brace
# Find the closing brace of EXTENDED_HANDLERS (which is now at a different line)
brace_count = 0
for i in range(ext_start, len(lines)):
    line = lines[i]
    brace_count += line.count('{')
    brace_count -= line.count('}')
    if brace_count == 0 and i > ext_start:
        # Found the closing brace, insert before it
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
        lines.insert(i, '''    # Math Engine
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

with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'w') as f:
    f.writelines(lines)

print('Done!')