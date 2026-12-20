from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

def test_health() -> None:
    response = client.get('/health')
    assert response.status_code == 200
    assert response.json() == {'status': 'ok'}

def test_create_and_list_item() -> None:
    created = client.post('/items', json={'name': 'First item', 'notes': 'starter'})
    assert created.status_code == 201
    assert created.json()['name'] == 'First item'
    listed = client.get('/items')
    assert listed.status_code == 200
    assert any(item['name'] == 'First item' for item in listed.json())
