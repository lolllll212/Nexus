import sys

with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'r') as f:
    content = f.read()

# Positions found:
# EXTENDED_HANDLERS starts at: 480497
# Dict ends at: 482743
# blender_inspect_blend in dict at: 482694
# _blender_inspect_blend function ends at: 478740

# Read new handlers content
with open('handlers_to_add.py', 'r') as f:
    new_handlers = f.read()

# Build new content:
# 1. Everything up to end of _blender_inspect_blend function (478740)
part1 = content[:478740]

# 2. New handler functions
part2 = '\n\n' + open('handlers_to_add.py').read() + '\n\n'

# 3. Content between blender_end and EXTENDED_HANDLERS start (478740 to 480497)
part3 = content[478740:480497]

# 4. EXTENDED_HANDLERS dict with new entries
# Dict content is from 480497 to 482743
dict_content = content[480497:482743]
lines = content[480497:482743].split('\n')

# Find the line with blender_inspect_blend
last_idx = -1
for i, line in enumerate(lines):
    if 'blender_inspect_blend' in line:
        last_idx = i
        break

print(f"Last entry at line {last_idx}")

# Build new dict lines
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

new_dict = '\n'.join(new_dict_lines)

# Build final content
final = (
    content[:478740] +  # Up to end of _blender_inspect_blend
    '\n\n' + open('handlers_to_add.py').read() + '\n\n' +
    content[478740:480497] +  # Between blender end and EXTENDED_HANDLERS
    'EXTENDED_HANDLERS: dict[str, Any] = {\n' +
    '\n'.join(new_lines) +
    content[482744:]  # Rest after dict
)

with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'w') as f:
    f.write(final_content)

print('Done!')