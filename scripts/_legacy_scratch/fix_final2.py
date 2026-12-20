# Read the file
with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'r', encoding='utf-8') as f:
    content = f.read()

# Find the EXTENDED_HANDLERS dict start
dict_start_marker = 'EXTENDED_HANDLERS: dict[str, Any] = {'
dict_start = content.find(dict_start_marker)
if dict_start == -1:
    print("ERROR: Could not find EXTENDED_HANDLERS dict start")
    exit(1)

# Find the end of the dict - find the matching closing brace
depth = 0
dict_end = None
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
prefix = content[:dict_start]  # Everything before the dict
dict_body = content[dict_start:dict_end]  # The dict itself
suffix = content[dict_end:]  # Everything after the dict (function implementations)

# Split dict_body into header line + items + closing brace
dict_lines = dict_body.split('\n')
# First line is "EXTENDED_HANDLERS: dict[str, Any] = {"
# Last line is "}"
# Everything in between are the entries

dict_header = dict_lines[0]  # "EXTENDED_HANDLERS: dict[str, Any] = {"
dict_entries_lines = dict_lines[1:-1]  # Everything between { and }
dict_closing = dict_lines[-1]  # "}"

# Reassemble: prefix + dict_header + function_impls + dict_entries + dict_closing + suffix
new_content = prefix + dict_header + '\n' + suffix + '\n' + '\n'.join(dict_entries_lines) + '\n' + dict_closing + '\n'

# Write back
with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'w', encoding='utf-8') as f:
    f.write(new_content)

print(f'Wrote {len(new_content)} characters')
print(f'Original: {len(content)} characters')
print(f'Difference: {len(new_content) - len(content)} characters')