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

# Find the closing brace
dict_end = None
for i in range(dict_start + 1, len(lines)):
    if lines[i].strip() == '}':
        dict_end = i
        break

if dict_end is None:
    print("ERROR: Could not find dict closing brace")
    exit(1)

print(f'Dict starts at line {dict_start+1}, ends at line {dict_end+1}')

# Everything before the dict header line (lines 0 to dict_start-1)
prefix = lines[:dict_start-7]  # Exclude tool entries (dict_start-7 to dict_start-1)

# The dict header line
dict_header = lines[dict_start]

# Everything after the dict closing brace (function implementations)
suffix = lines[dict_end+1:]

# The dict entries (between header line and closing brace)
# lines[dict_start+1:dict_end] would be lines 12826-12865 which are FUNCTION IMPLEMENTATIONS, NOT tool entries
# The tool entries are at lines dict_start-7 to dict_start-1 (12818-12824)
tool_entries = lines[dict_start-7:dict_start]  # lines 12818-12824

# Reassemble: prefix + suffix(functions) + dict_header + dict_entries + closing brace
new_lines = []
new_lines.extend(prefix)           # Everything before tool entries (lines 0-12817)
new_lines.extend(suffix)           # All function implementations (lines 12826-12865)
new_lines.append(lines[dict_start]) # The dict header line
new_lines.extend(tool_entries)      # All tool entries (lines 12818-12824)
new_lines.append('}\n')             # Closing brace

# Write the file
with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'w', encoding='utf-8') as f:
    f.writelines(new_lines)

print(f'Wrote {len(new_lines)} lines')