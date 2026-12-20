"""Small, testable FastAPI starter with an in-memory item store."""

from __future__ import annotations

from itertools import count

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

app = FastAPI(title="Nexus Training Coding Result", version='0.1.0')

class ItemCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    notes: str = ''

class Item(ItemCreate):
    id: int

_ids = count(1)
_items: dict[int, Item] = {}

@app.get('/health')
def health() -> dict[str, str]:
    return {'status': 'ok'}

@app.get('/')
def root() -> dict[str, str]:
    return {'message': "Nexus Training Coding Result API is running"}

@app.get('/items', response_model=list[Item])
def list_items() -> list[Item]:
    return list(_items.values())

@app.post('/items', response_model=Item, status_code=201)
def create_item(payload: ItemCreate) -> Item:
    item = Item(id=next(_ids), **payload.model_dump())
    _items[item.id] = item
    return item

@app.get('/items/{item_id}', response_model=Item)
def get_item(item_id: int) -> Item:
    try:
        return _items[item_id]
    except KeyError as exc:
        raise HTTPException(status_code=404, detail='Item not found') from exc

@app.delete('/items/{item_id}', status_code=204)
def delete_item(item_id: int) -> None:
    _items.pop(item_id, None)
