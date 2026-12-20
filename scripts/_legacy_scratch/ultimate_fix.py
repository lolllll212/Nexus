import sys

with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'r') as f:
    content = f.read()

# Positions found:
# EXTENDED_HANDLERS starts at: 480497
# EXTENDED_HANDLERS ends at: 482743
# _blender_inspect_blend function ends at: 478740
# blender_inspect_blend in dict at: 482694 (relative to ext_start: 482694-480497=2197)

# Read new handlers content
with open('handlers_to_add.py', 'r') as f:
    new_handlers = f.read()

# Build new content using string slicing
# 1. Everything up to end of _blender_inspect_blend function (478740)
part1 = content[:478740]

# 2. New handler functions
part2 = '\n\n' + open('handlers_to_add.py').read() + '\n\n'

# 3. Content between blender_end and EXTENDED_HANDLERS start (478740 to 480497)
part3 = content[478740:480497]

# 4. EXTENDED_HANDLERS dict with new entries
# The dict starts at 480497, ends at 482743
# blender_inspect_blend in dict at 482694 (relative: 482694-480497=2197)
# We need to insert new entries after the blender_inspect_blend entry

# Get the dict content
dict_content = content[480497:482743]
# Find the line with blender_inspect_blend
lines = content[480497:482743].split('\n')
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

new_dict_content = '\n'.join(new_dict_lines)

# Build final content
final_content = (
    content[:478740] +  # Up to end of _blender_inspect_blend
    '\n\n' + open('handlers_to_add.py').read() + '\n\n' +  # New handlers
    content[478740:480497] +  # Between blender end and EXTENDED_HANDLERS
    '\n'.join([
        'EXTENDED_HANDLERS: dict[str, Any] = {',
        *[
            '    "web_search": _web_search,',
            '    "web_fetch": _web_fetch,',
            '    "calculator": _calculator,',
            '    "run_python": _run_python,',
            '    "run_shell": _run_shell,',
            '    "read_file": _read_file,',
            '    "write_file": _write_file,',
            '    "list_directory": _list_directory,',
            '    "edit_file": _edit_file,',
            '    "delete_file": _delete_file,',
            '    "create_directory": _create_directory,',
            '    "screenshot": _screenshot,',
            '    "mouse_click": _mouse_click,',
            '    "keyboard_type": _keyboard_type,',
            '    "create_repository": _create_repository,',
            '    "project_scan": _project_scan,',
            '    "find_files": _find_files,',
            '    "directory_tree": _directory_tree,',
            '    "read_files": _read_files,',
            '    "file_outline": _file_outline,',
            '    "find_symbol": _find_symbol,',
            '    "code_diagnostics": _code_diagnostics,',
            '    "project_checks": _project_checks,',
            '    "secret_scan": _secret_scan,',
            '    "release_readiness": _release_readiness,',
            '    "changelog_draft": _changelog_draft,',
            '    "write_files": _write_files,',
            '    "batch_edit_files": _batch_edit_files,',
            '    "move_path": _move_path,',
            '    "copy_path": _copy_path,',
            '    "delete_directory": _delete_directory,',
            '    "json_query": _json_query,',
            '    "json_transform": _json_transform,',
            '    "current_datetime": _current_datetime,',
            '    "diff_text": _diff_text,',
            '    "hash_text": _hash_text,',
            '    "base64_encode": _base64_encode,',
            '    "git_info": _git_info,',
            '    "git_commit": _git_commit,',
            '    "git_push": _git_push,',
            '    "git_pull": _git_pull,',
            '    "git_diff": _git_diff,',
            '    "http_request": _http_request,',
            '    "grep": _grep,',
            '    "system_info": _system_info,',
            '    "find_databases": _find_databases,',
            '    "query_database": _query_database,',
            '    "process_multimodal_media": _process_multimodal_media,',
            '    "pytest_runner": _pytest_runner,',
            '    "csv_query": _csv_query,',
            '    "memory_graph_query": _memory_graph_query,',
            '    "code_search_semantic": _code_search_semantic,',
            '    "dependency_audit": _dependency_audit,',
            '    "regex_extract": _regex_extract,',
            '    "blender_create_object": _blender_create_object,',
            '    "blender_set_transform": _blender_set_transform,',
            '    "blender_set_material": _blender_set_material,',
            '    "blender_physics_sim": _blender_physics_sim,',
            '    "blender_render_scene": _blender_render_scene,',
            '    "blender_inspect_blend": _blender_inspect_blend,',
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
        ] + ['}']  # closing brace
        # The rest of the file after the dict
        + content[482744:]
)

with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'w') as f:
    f.write(final_content)

print('Done!')