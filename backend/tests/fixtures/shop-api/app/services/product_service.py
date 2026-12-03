"""Catalog management service."""

from typing import Optional
from fastapi import HTTPException, status

from app.models.product import Product, ProductCreate, ProductUpdate
from app.storage import fixed_now, store


def list_products(
    *,
    category: Optional[str] = None,
    query: Optional[str] = None,
    active_only: bool = True,
) -> list[Product]:
    """Return products filtered by category, text query, and active status."""
    items = list(store.products.values())
    if active_only:
        items = [p for p in items if p.active]
    if category:
        cat_lower = category.strip().lower()
        items = [p for p in items if p.category.lower() == cat_lower]
    if query:
        q_lower = query.strip().lower()
        items = [
            p
            for p in items
            if q_lower in p.name.lower() or q_lower in p.description.lower() or q_lower in p.sku.lower()
        ]
    return sorted(items, key=lambda p: p.id)


def get_product(product_id: str) -> Product:
    """Fetch a single product by ID or raise 404."""
    product = store.products.get(product_id)
    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Product '{product_id}' not found.",
        )
    return product


def create_product(payload: ProductCreate) -> Product:
    """Create a new catalog product ensuring unique SKU."""
    sku_norm = payload.sku.strip().upper()
    for existing in store.products.values():
        if existing.sku.upper() == sku_norm:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Product with SKU '{sku_norm}' already exists.",
            )
    product = Product(
        id=store.next_id("prod"),
        sku=sku_norm,
        name=payload.name.strip(),
        description=payload.description.strip(),
        category=payload.category.strip().lower(),
        price=round(payload.price, 2),
        stock=payload.stock,
        active=payload.active,
        created_at=fixed_now(),
    )
    store.products[product.id] = product
    return product


def update_product(product_id: str, payload: ProductUpdate) -> Product:
    """Apply partial updates to an existing product."""
    product = get_product(product_id)
    updates = payload.model_dump(exclude_unset=True)
    if "price" in updates and updates["price"] is not None:
        updates["price"] = round(updates["price"], 2)
    if "category" in updates and updates["category"] is not None:
        updates["category"] = updates["category"].strip().lower()
    updated = product.model_copy(update=updates)
    store.products[product_id] = updated
    return updated


def delete_product(product_id: str) -> None:
    """Remove a product from the catalog."""
    get_product(product_id)
    del store.products[product_id]
