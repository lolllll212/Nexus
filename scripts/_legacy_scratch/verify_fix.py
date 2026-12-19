with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'r') as f:
    content = f.read()

# Check if _math_symbolic function exists
idx = content.find('async def _math_symbolic')
print('_math_symbolic function:', 'found' if idx != -1 else 'NOT FOUND')

# Check EXTENDED_HANDLERS
idx = content.find('EXTENDED_HANDLERS')
print('EXTENDED_HANDLERS at:', content.find('EXTENDED_HANDLERS'))

# Check if math_symbolic is in the dict
idx = content.find('"math_symbolic"')
print('math_symbolic in dict:', content.find('"math_symbolic"'))

# Check if handlers_to_add functions are in the file
idx = content.find('async def _math_symbolic')
print('_math_symbolic function:', 'found' if idx != -1 else 'NOT FOUND')

idx = content.find('async def _math_numeric')
print('_math_numeric function:', 'found' if idx != -1 else 'NOT FOUND')

idx = content.find('async def _physics_classical')
print('_physics_classical function:', 'found' if idx != -1 else 'NOT FOUND')

idx = content.find('async def _reasoning_logic')
print('_reasoning_logic function:', 'found' if idx != -1 else 'NOT FOUND')