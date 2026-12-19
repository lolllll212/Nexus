import sys

with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'r') as f:
    content = f.read()

# Find the position where EXTENDED_HANDLERS dict starts
ext_start = content.find('EXTENDED_HANDLERS: dict[str, Any] = {')
if ext_start == -1:
    print("ERROR: Could not find EXTENDED_HANDLERS start")
    sys.exit(1)

# Find the end of EXTENDED_HANDLERS dict (matching closing brace)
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

# Find the end of _blender_inspect_blend function
blender_func_start = content.find('async def _blender_inspect_blend')
if blender_func_start == -1:
    print("ERROR: Could not find _blender_inspect_blend function")
    sys.exit(1)

# Find end of _blender_inspect_blend function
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

# Read the new handlers content
with open('handlers_content.py', 'r') as f:
    new_handlers = f.read()

# Insert new handler functions before EXTENDED_HANDLERS dict
# The EXTENDED_HANDLERS dict starts at ext_start
# We need to insert the new handler functions right before the EXTENDED_HANDLERS dict
new_content = content[:ext_start] + '\n\n' + open('handlers_content.py', 'r').read() + '\n\n' + content[ext_start:]

# Now add the new entries to the EXTENDED_HANDLERS dict
# Find the new position of the closing brace
# The dict ends with '}' followed by newline
ext_end_new = new_content.find('}', ext_start)
while ext_end < len(new_content) - 1 and new_content[ext_end:ext_end+2] != '}\n':
    ext_end = new_content.find('}', ext_end + 1)

# Insert new entries before the closing brace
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

# Insert before the closing brace
final_content = new_content[:ext_end] + '\n' + new_entries + '\n' + new_content[ext_end:]

with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'w') as f:
    f.write(final_content)

print('Done!')