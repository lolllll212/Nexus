with open('src/nexus/infrastructure/adapters/execution/extended_tools.py', 'r') as f:
    content = f.read()

# Check if _math_symbolic is in the file
idx = content.find('_math_symbolic')
print('_math_symbolic found at:', content.find('_math_symbolic'))

# Check EXTENDED_HANDLERS
idx = content.find('EXTENDED_HANDLERS')
print('EXTENDED_HANDLERS at:', content.find('EXTENDED_HANDLERS'))

# Check if math_symbolic is in the dict
idx = content.find('"math_symbolic"')
print('math_symbolic in dict:', content.find('"math_symbolic"'))

# Check if handlers are defined
idx = content.find('async def _math_symbolic')
print('_math_symbolic function at:', content.find('async def _math_symbolic'))