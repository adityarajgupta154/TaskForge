# Inventory Service

A deterministic warehouse and SKU stock-management service built with Node 20, TypeScript, Express, and Jest.

## Quickstart

```bash
npm install
npm run build
npm test
```

## Endpoints

- `GET /health` — Service health probe
- `GET /warehouses`, `POST /warehouses`, `GET /warehouses/:warehouseId`, `GET /warehouses/:warehouseId/valuation`
- `GET /items`, `POST /items`, `GET /items/:sku`
- `POST /items/:sku/adjust` — Restock or deduct on-hand inventory
- `POST /items/:sku/reserve`, `POST /reservations/:reservationId/release` — Hold & release stock
- `POST /transfers` — Move available stock between warehouses
- `GET /alerts/low-stock` — List SKUs at or below reorder threshold
