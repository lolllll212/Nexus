#!/usr/bin/env python3
"""Fix extended_tools.py by moving function definitions before the dict."""

import re

with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'r', encoding='utf-8') as f:
    content = f.read()

# Find the EXTENDED_HANDLERS dict start and end
dict_start_marker = 'EXTENDED_HANDLERS: dict[str, Any] = {'
dict_start = content.find(dict_start_marker)
if dict_start == -1:
    print("ERROR: Could not find EXTENDED_HANDLERS dict start")
    exit(1)

# Find the closing } of the dict (the last } at column 0 after dict_start)
# We need to find the matching closing brace
depth = 0
dict_end = -1
for i in range(dict_start, len(content)):
    ch = content[i]
    if ch == '{':
        depth += 1
    elif ch == '}':
        depth -= 1
        if depth == 0:
            dict_end = i + 1  # include the closing }
            break

if dict_end == -1:
    print("ERROR: Could not find dict closing brace")
    exit(1)

print(f"Dict starts at char {dict_start}, ends at char {dict_end}")

# Split into three parts:
# prefix: everything before the dict
# dict_body: everything from dict_start to dict_end (the dict itself)
# suffix: everything after dict_end

prefix = content[:dict_start]
dict_body = content[dict_start:dict_end]
suffix = content[dict_end:]

# The dict_body contains the dict entries followed by function definitions
# We need to separate them: find where the dict entries end and functions begin
# The dict ends with "}" at column 0. Let's find the first line that starts with "}"
# within the dict_body

dict_body_lines = dict_body.split('\n')
dict_body_end = None
for i, line in enumerate(dict_body_lines):
    if line.strip() == '}':
        dict_body_end = i
        break

if dict_body_end is None:
    print("ERROR: Could not find closing } in dict body")
    exit(1)

# The dict entries are lines 0 to dict_body_end (inclusive)
# The function implementations are lines dict_body_end+1 to end
dict_entries = '\n'.join(dict_body_lines[:dict_body_end+1])
function_impls = '\n'.join(dict_body_lines[dict_body_end+1:])

print(f"Dict body lines: {len(dict_body_lines)}, entries end at line {dict_body_end}")

# Reassemble: prefix + dict_entries + '\n' + function_impls
new_content = prefix + dict_entries + '\n' + function_impls

# Write back
with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'w', encoding='utf-8') as f:
    f.write(new_content)

print(f'Wrote {len(new_content)} characters')
print(f'Original: {len(content)} characters')
print(f'Difference: {len(new_content) - len(content)} characters')