import request from "supertest";
import { app } from "../src/app";
import { resetStore } from "../src/store/memoryStore";

beforeEach(() => {
  resetStore(true);
});

describe("Inventory items & reservations API", () => {
  test("GET /health returns service ok", async () => {
    const res = await request(app).get("/health");
    expect(res.status).toBe(200);
    expect(res.body).toEqual({ status: "ok", service: "inventory-service" });
  });

  test("GET /items lists seeded items sorted by warehouse and SKU", async () => {
    const res = await request(app).get("/items").query({ warehouseId: "wh-east" });
    expect(res.status).toBe(200);
    expect(res.body).toHaveLength(2);
    expect(res.body.map((i: { sku: string }) => i.sku)).toEqual(["SKU-KB-01", "SKU-MS-02"]);
  });

  test("POST /items creates a new SKU item", async () => {
    const res = await request(app).post("/items").send({
      sku: "sku-mon-03",
      name: "4K Monitor",
      warehouseId: "wh-east",
      unitPriceUsd: 399,
      onHand: 15,
      reorderThreshold: 4,
    });
    expect(res.status).toBe(201);
    expect(res.body.sku).toBe("SKU-MON-03");
    expect(res.body.onHand).toBe(15);
  });

  test("POST /items/:sku/adjust restocks and blocks below reserved", async () => {
    const add = await request(app)
      .post("/items/SKU-KB-01/adjust")
      .send({ warehouseId: "wh-east", delta: 5 });
    expect(add.status).toBe(200);
    expect(add.body.onHand).toBe(30);

    const tooLow = await request(app)
      .post("/items/SKU-KB-01/adjust")
      .send({ warehouseId: "wh-east", delta: -28 });
    expect(tooLow.status).toBe(409);
  });

  test("POST /items/:sku/reserve and release update reserved counts", async () => {
    const reserved = await request(app)
      .post("/items/SKU-MS-02/reserve")
      .send({ warehouseId: "wh-east", quantity: 3, referenceId: "ord-100" });
    expect(reserved.status).toBe(201);
    expect(reserved.body.id).toBe("res-1");

    const itemAfterReserve = await request(app)
      .get("/items/SKU-MS-02")
      .query({ warehouseId: "wh-east" });
    expect(itemAfterReserve.body.reserved).toBe(3);

    const released = await request(app).post("/reservations/res-1/release").send();
    expect(released.status).toBe(200);
    expect(released.body.released).toBe(true);
  });

  test("GET /alerts/low-stock reports SKUs at or below reorder threshold", async () => {
    const res = await request(app).get("/alerts/low-stock").query({ warehouseId: "wh-east" });
    expect(res.status).toBe(200);
    expect(res.body.map((i: { sku: string }) => i.sku)).toEqual(["SKU-MS-02"]);
  });
});
