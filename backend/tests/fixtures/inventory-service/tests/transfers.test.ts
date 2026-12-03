import request from "supertest";
import { app } from "../src/app";
import { resetStore } from "../src/store/memoryStore";

beforeEach(() => {
  resetStore(true);
});

describe("Warehouses & transfers API", () => {
  test("POST /warehouses registers a warehouse and rejects duplicates", async () => {
    const created = await request(app).post("/warehouses").send({
      id: "wh-eu",
      name: "EU Central",
      region: "eu-central",
    });
    expect(created.status).toBe(201);
    expect(created.body.id).toBe("wh-eu");

    const dup = await request(app).post("/warehouses").send({
      id: "wh-eu",
      name: "Duplicate",
      region: "eu-central",
    });
    expect(dup.status).toBe(409);
  });

  test("POST /transfers moves available stock between warehouses", async () => {
    const res = await request(app).post("/transfers").send({
      sku: "SKU-KB-01",
      fromWarehouseId: "wh-east",
      toWarehouseId: "wh-west",
      quantity: 10,
    });
    expect(res.status).toBe(201);
    expect(res.body.id).toBe("trf-1");

    const east = await request(app).get("/items/SKU-KB-01").query({ warehouseId: "wh-east" });
    const west = await request(app).get("/items/SKU-KB-01").query({ warehouseId: "wh-west" });
    expect(east.body.onHand).toBe(15);
    expect(west.body.onHand).toBe(22);
  });

  test("POST /transfers rejects transfers exceeding available stock", async () => {
    const res = await request(app).post("/transfers").send({
      sku: "SKU-KB-01",
      fromWarehouseId: "wh-east",
      toWarehouseId: "wh-west",
      quantity: 22,
    });
    expect(res.status).toBe(409);
  });

  test("GET /warehouses/:warehouseId/valuation computes SKU totals", async () => {
    const res = await request(app).get("/warehouses/wh-east/valuation");
    expect(res.status).toBe(200);
    expect(res.body.skuCount).toBe(2);
    expect(res.body.totalUnits).toBe(33);
    expect(res.body.totalValueUsd).toBe(3725.75);
  });
});
