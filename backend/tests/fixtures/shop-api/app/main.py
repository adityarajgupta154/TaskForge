"""FastAPI application entrypoint for Shop API."""

from fastapi import FastAPI

from app.routers import cart, orders, pricing, products, users

app = FastAPI(title="Shop API", version="0.1.0")

app.include_router(products.router)
app.include_router(users.router)
app.include_router(cart.router)
app.include_router(pricing.router)
app.include_router(orders.router)


@app.get("/health")
def health() -> dict[str, str]:
    """Return service health status."""
    return {"status": "ok", "service": "shop-api"}
