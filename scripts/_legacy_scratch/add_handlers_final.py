import sys

with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'r') as f:
    content = f.read()

# Find the position of EXTENDED_HANDLERS dict start
ext_start = content.find('EXTENDED_HANDLERS: dict[str, Any] = {')
if ext_start == -1:
    print("ERROR: Could not find EXTENDED_HANDLERS start")
    sys.exit(1)

# Find the position right after the _blender_inspect_blend function ends
# The function ends with "    }" followed by blank lines and then "EXTENDED_HANDLERS"
blender_end = content.find('async def _blender_inspect_blend')
if blender_end == -1:
    print("ERROR: Could not find _blender_inspect_blend function")
    sys.exit(1)

# Find the end of _blender_inspect_blend function
brace_count = 0
blender_end_pos = -1
in_function = False
for i in range(content.find('async def _blender_inspect_blend'), len(content)):
    if content[i] == '{':
        if not in_function:
            in_function = True
        brace_count += 1
    elif content[i] == '}':
        brace_count -= 1
        if brace_count == 0 and in_function:
            handler_insert_pos = i + 1
            break

print(f"Handler insert position: {handler_insert_pos}")

# Find EXTENDED_HANDLERS dict start
ext_start = content.find('EXTENDED_HANDLERS: dict[str, Any] = {')
if ext_start == -1:
    print("ERROR: Could not find EXTENDED_HANDLERS start")
    sys.exit(1)

# Find the closing brace of EXTENDED_HANDLERS
brace_count = 0
ext_end = -1
for i in range(ext_start, len(content)):
    if content[i] == '{':
        brace_count += 1
    elif content[i] == '}':
        brace_count -= 1
        if brace_count == 0:
            ext_end = i + 1  # Include the closing brace
            break

print(f"EXTENDED_HANDLERS: start={ext_start}, end={ext_end}")

# Read the new handlers content
with open('handlers_content.py', 'r') as f:
    new_handlers = f.read()

# Insert new handler functions before EXTENDED_HANDLERS dict
# The EXTENDED_HANDLERS dict starts at ext_start
# We need to insert the new handler functions before the EXTENDED_HANDLERS dict
content = content[:ext_start] + '\n\n' + new_handler_functions + '\n\n' + content[ext_start:]

# Now add the new entries to the EXTENDED_HANDLERS dict
# Find the closing brace of EXTENDED_HANDLERS (which has shifted)
ext_end_new = content.find('}', ext_start)
while content[ext_end_new:ext_end_new+2] != '}\n' and content[ext_end_new:ext_end_new+2] != '}\r':
    ext_end = content.find('}', ext_end + 1)

print("Done!")

# Write the modified content
with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'w') as f:
    f.write(content)

print("Done!")