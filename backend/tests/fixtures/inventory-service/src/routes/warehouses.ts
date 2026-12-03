import { Router } from "express";
import * as inventoryService from "../services/inventoryService";

export const warehousesRouter = Router();

warehousesRouter.get("/warehouses", (_req, res) => {
  res.json(inventoryService.listWarehouses());
});

warehousesRouter.post("/warehouses", (req, res, next) => {
  try {
    const created = inventoryService.createWarehouse(req.body);
    res.status(201).json(created);
  } catch (err) {
    next(err);
  }
});

warehousesRouter.get("/warehouses/:warehouseId", (req, res, next) => {
  try {
    res.json(inventoryService.getWarehouse(req.params.warehouseId));
  } catch (err) {
    next(err);
  }
});

warehousesRouter.get("/warehouses/:warehouseId/valuation", (req, res, next) => {
  try {
    res.json(inventoryService.getWarehouseValuation(req.params.warehouseId));
  } catch (err) {
    next(err);
  }
});
