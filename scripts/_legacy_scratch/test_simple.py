import json
import urllib.request
import sys

API_KEY = 'sk-local-dev'
BASE_URL = 'http://127.0.0.1:8000'

payload = {
    'message': 'What is 2+2?',
    'mode': 'general',
    'stream': True,
    'effort': 'fast',
    'extended_thinking': False,
    'deep_research': False,
    'artifacts': False,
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
print('Sending request...')
try:
    with urllib.request.urlopen(req, timeout=30) as resp:
        for line in resp:
            line = line.decode('utf-8', errors='replace').strip()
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
                print('[thought] ' + c[:200].encode('ascii', 'ignore').decode())
            elif t == 'answer':
                answer = ev.get('content', '')
                print('[answer] ' + answer[:200].encode('ascii', 'ignore').decode())
            elif t == 'done':
                print('[done]')
                break
            elif t == 'error':
                print('[error] ' + str(ev.get('content')))
except Exception as e:
    print('ERROR: ' + str(e))