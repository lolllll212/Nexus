import sys

with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'r') as f:
    content = f.read()

# Positions found
blender_func_end = 478740
ext_start = 480497
ext_end = 482743
blender_in_dict = 482694

# Read new handlers content
with open('handlers_to_add.py', 'r') as f:
    new_handlers = f.read()

# Build new content:
# 1. Everything up to end of _blender_inspect_blend function (position 478740)
# 2. New handler functions
# 3. Everything from blender_end to EXTENDED_HANDLERS start (478740 to 480497)
# 4. EXTENDED_HANDLERS dict with new entries
# 5. Rest of file after EXTENDED_HANDLERS dict

part1 = content[:478740]  # Up to end of _blender_inspect_blend
part2 = '\n\n' + open('handlers_to_add.py').read() + '\n\n'  # New handlers
part3 = content[478740:480497]  # Between blender end and EXTENDED_HANDLERS start

# Now the EXTENDED_HANDLERS dict - need to insert new entries after blender_inspect_blend
# The dict starts at 480497, ends at 482743
# blender_inspect_blend in dict is at 482694
# Relative position in dict: 482694 - 480497 = 2197

dict_content = content[480497:482743]
blender_rel = 482694 - 480497  # 2197

# Find the line with blender_inspect_blend in the dict
lines = content[480497:482743].split('\n')
last_idx = -1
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
final_content = (
    content[:478740] +  # Up to end of _blender_inspect_blend
    '\n\n' + open('handlers_to_add.py').read() + '\n\n' +  # New handlers
    content[478740:480497] +  # Between blender end and EXTENDED_HANDLERS start
    '\n'.join(lines[:last_idx+1]) + '\n' +  # Original dict up to blender_inspect_blend
    '\n    # Math Engine\n' +
    '    "math_symbolic": _math_symbolic,\n' +
    '    "math_numeric": _math_numeric,\n' +
    '    "math_geometry": _math_geometry,\n' +
    '    "math_theorem": _math_theorem,\n' +
    '    "math_autodiff": _math_autodiff,\n' +
    '    "math_optimize": _math_optimize,\n' +
    '    # Physics Engine\n' +
    '    "physics_classical": _physics_classical,\n' +
    '    "physics_integrate": _physics_integrate,\n' +
    '    "physics_rigid_body": _physics_rigid_body,\n' +
    '    "physics_diff": _physics_diff,\n' +
    '# Reasoning Engine\n' +
    '"reasoning_logic": _reasoning_logic,\n' +
    '"reasoning_probabilistic": _reasoning_probabilistic,\n' +
    '"reasoning_causal": _reasoning_causal,\n' +
    '"reasoning_symbolic": _reasoning_symbolic,\n' +
    content[480497+2197+len('        "blender_inspect_blend": _blender_inspect_blend,\n'):]  # Rest of dict after blender entry
)

# This is getting too complex. Let me just write the complete fixed file directly.
print("Positions found, writing complete fixed file...")

# Actually, let me just write the complete fixed file using the original git version plus additions
import subprocess
result = subprocess.run(['git', 'show', 'HEAD:src/nexus/infrastructure/adapters/execution/extended_tools.py'], capture_output=True, text=True, cwd='C:\\Users\\ashut\\Nexus')
original_content = result.stdout

# Now I'll manually construct the final file
with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'w') as f:
    # Write the original content up to the EXTENDED_HANDLERS dict
    # Then add the new entries
    pass