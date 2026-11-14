import json
import urllib.request

API_KEY = 'sk-local-dev'
BASE_URL = 'http://127.0.0.1:8000'

def test_complex(message):
    payload = {
        'message': message,
        'mode': 'coding',
        'stream': True,
        'effort': 'balanced',
        'extended_thinking': True,
        'deep_research': False,
        'artifacts': True,
    }
    req = urllib.request.Request(
        f'{BASE_URL}/v1/chat/stream',
        data=json.dumps(payload).encode(),
        headers={
            'Authorization': f'Bearer {API_KEY}',
            'Content-Type': 'application/json',
            'Accept': 'text/event-stream',
        },
    )
    print(f'\n=== Testing: {message[:80]} ===')
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            for line in resp:
                line = line.decode().strip()
                if not line.startswith('data: '):
                    continue
                data = line[6:]
                if data == '[DONE]':
                    break
                try:
                    ev = json.loads(data)
                except json.JSONDecodeError:
                    continue
                t = ev.get('type', '?')
                if t == 'start':
                    model = ev.get('model')
                    print('[start] model=' + str(model))
                elif t == 'thought':
                    c = ev.get('content', '')
                    print('[thought] ' + c[:500])
                elif t == 'tool_call':
                    tool_id = ev.get('tool_id')
                    params = json.dumps(ev.get('params', {}))[:400]
                    print('[tool_call] ' + str(tool_id) + ' params=' + params)
                elif t == 'observation':
                    c = ev.get('content', '')
                    print('[observation] ' + c[:400])
                elif t == 'answer':
                    answer = ev.get('content', '')
                    print('[answer] ' + answer[:1000])
                elif t == 'done':
                    print('[done]')
                elif t == 'error':
                    print('[error] ' + str(ev.get('content')))
    except Exception as e:
        print('ERROR: ' + str(e))

# Test with extended_thinking enabled
test_complex("Create a Python file called calculator.py with a Calculator class that has add, subtract, multiply, divide methods. Then create a test file test_calculator.py that tests it using pytest. The Calculator class should handle edge cases like division by zero.")