import sys

with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'r') as f:
    lines = f.readlines()

# Line numbers (1-indexed):
# _blender_inspect_blend function ends at line 12461
# EXTENDED_HANDLERS starts at line 12400
# EXTENDED_HANDLERS ends at line 12461
# blender_inspect_blend in dict at line 12460

# Read new handlers
with open('handlers_to_add.py', 'r') as f:
    new_handlers = f.read()

# Build new lines
new_lines = []

# 1. Everything up to end of _blender_inspect_blend function (line 12461)
new_lines = lines[:12461]

# 2. Add blank line and new handlers
new_lines.append('\n\n')
with open('handlers_to_add.py', 'r') as f:
    new_lines.extend(f.read().splitlines(keepends=True))
new_lines.append('\n\n')

# 3. Everything from end of _blender_inspect_blend to EXTENDED_HANDLERS start
new_lines.extend(lines[12461:12400])

# 4. EXTENDED_HANDLERS dict with new entries
# First, the original dict lines up to and including blender_inspect_blend
new_lines.extend(lines[12400:12400+60])  # lines 12400-12460 (inclusive)

# 2. Add new entries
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
    '# Reasoning Engine\n',
    '"reasoning_logic": _reasoning_logic,\n',
    '"reasoning_probabilistic": _reasoning_probabilistic,\n',
    '"reasoning_causal": _reasoning_causal,\n',
    '"reasoning_symbolic": _reasoning_symbolic,\n',
])

# 3. The rest of the dict (after blender_inspect_blend)
new_lines.extend(lines[12460:12461])

# 4. Rest of file after EXTENDED_HANDLERS
new_lines.extend(lines[12461:])

# Write the new file
with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'w') as f:
    f.writelines(new_lines)

print('Done!')