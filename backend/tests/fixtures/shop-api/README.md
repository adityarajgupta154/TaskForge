# Shop API

A compact, deterministic e-commerce REST API built with Python 3.11 and FastAPI.
Provides product catalog management, user accounts, shopping cart operations, pricing calculation (subtotal, tax, shipping), and order lifecycle handling.

## Quickstart

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8001
```

## Endpoints

- `GET /health` — Service health check
- `GET /products`, `POST /products`, `GET /products/{product_id}`, `PATCH /products/{product_id}`, `DELETE /products/{product_id}`
- `POST /users`, `GET /users/{user_id}`, `PATCH /users/{user_id}`
- `GET /cart/{user_id}`, `POST /cart/{user_id}/items`, `PATCH /cart/{user_id}/items/{product_id}`, `DELETE /cart/{user_id}/items/{product_id}`, `DELETE /cart/{user_id}`
- `GET /pricing/quote/{user_id}`
- `POST /orders/{user_id}/checkout`, `GET /orders/{order_id}`, `GET /users/{user_id}/orders`, `POST /orders/{order_id}/cancel`

## Running Tests

```bash
pytest -v
```
