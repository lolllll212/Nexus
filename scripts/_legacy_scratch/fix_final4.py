# Read the file
with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'r', encoding='utf-8') as f:
    lines = f.readlines()

# Find EXTENDED_HANDLERS dict start
dict_start = None
for i, line in enumerate(lines):
    if 'EXTENDED_HANDLERS: dict[str, Any] = {' in line:
        dict_start = i
        break

if dict_start is None:
    print("ERROR: Could not find EXTENDED_HANDLERS dict start")
    exit(1)

# Find the closing } of the dict (first } at column 0 after dict_start)
dict_end = None
for i in range(dict_start + 1, len(lines)):
    if lines[i].strip() == '}':
        dict_end = i
        break

if dict_end is None:
    print("ERROR: Could not find dict closing brace")
    exit(1)

print(f'Dict starts at line {dict_start+1}, ends at line {dict_end+1}')

# Everything before the dict header line
prefix = lines[:dict_start]

# The dict header line
dict_header_line = lines[dict_start]  # "EXTENDED_HANDLERS: dict[str, Any] = {\n"

# Everything after the dict closing brace
suffix = lines[dict_end+1:]  # Everything after the }

# The dict entries are lines between dict_start+1 and dict_end-1
dict_entries = lines[dict_start+1:dict_end]

# Reassemble: prefix + dict_header + suffix(functions) + dict_entries + closing brace
new_lines = []
new_lines.extend(prefix)  # Everything before the dict
new_lines.append(lines[dict_start])  # The dict header line "EXTENDED_HANDLERS: dict[str, Any] = {\n"
new_lines.extend(suffix)  # All function implementations
new_lines.extend(dict_entries)  # All dict entries
new_lines.append('}\n')  # Closing brace

# Write the file
with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'w', encoding='utf-8') as f:
    f.writelines(new_lines)

print(f'Wrote {len(new_lines)} lines')