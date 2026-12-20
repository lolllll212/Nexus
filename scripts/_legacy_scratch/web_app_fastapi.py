"""Minimal FastAPI web app demonstrating the chosen framework.

This is a self-contained, runnable example that can be started with:
    uvicorn web_app_fastapi:app --reload
"""

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from typing import List, Optional

app = FastAPI(
    title="Nexus FastAPI Demo",
    description="A minimal FastAPI web application",
    version="0.1.0",
)


# Request/response models
class Item(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    price: float


class CreateItem(BaseModel):
    name: str
    description: Optional[str] = None
    price: float


# In-memory "database"
items_db: dict[int, Item] = {}
next_id = 1


@app.get("/", tags=["root"])
async def read_root() -> dict:
    """Root endpoint returning a welcome message."""
    return {"message": "Welcome to the Nexus FastAPI Demo"}


@app.get("/items", response_model=List[Item], tags=["items"])
async def list_items() -> list[Item]:
    """List all items."""
    return list(items_db.values())


@app.post("/items", response_model=Item, status_code=201, tags=["items"])
async def create_item(item: CreateItem) -> Item:
    """Create a new item."""
    global next_id
    new_item = Item(id=next_id, name=item.name, description=item.description, price=item.price)
    items_db[next_id] = new_item
    next_id += 1
    return new_item


@app.get("/items/{item_id}", response_model=Item, tags=["items"])
async def get_item(item_id: int) -> Item:
    """Retrieve a single item by ID."""
    if item_id not in items_db:
        raise HTTPException(status_code=404, detail="Item not found")
    return items_db[item_id]


@app.put("/items/{item_id}", response_model=Item, tags=["items"])
async def update_item(item_id: int, item: CreateItem) -> Item:
    """Update an existing item."""
    if item_id not in items_db:
        raise HTTPException(status_code=404, detail="Item not found")
    updated = Item(id=item_id, name=item.name, description=item.description, price=item.price)
    items_db[item_id] = updated
    return updated


@app.delete("/items/{item_id}", tags=["items"], status_code=204)
async def delete_item(item_id: int) -> None:
    """Delete an item by ID."""
    if item_id not in items_db:
        raise HTTPException(status_code=404, detail="Item not found")
    del items_db[item_id]
    return None