import { Router } from "express";
import * as inventoryService from "../services/inventoryService";

export const itemsRouter = Router();

itemsRouter.get("/items", (req, res) => {
  const warehouseId = typeof req.query.warehouseId === "string" ? req.query.warehouseId : undefined;
  res.json(inventoryService.listItems(warehouseId));
});

itemsRouter.post("/items", (req, res, next) => {
  try {
    const item = inventoryService.createItem(req.body);
    res.status(201).json(item);
  } catch (err) {
    next(err);
  }
});

itemsRouter.get("/items/:sku", (req, res, next) => {
  try {
    const warehouseId = typeof req.query.warehouseId === "string" ? req.query.warehouseId : "wh-east";
    res.json(inventoryService.getItem(req.params.sku, warehouseId));
  } catch (err) {
    next(err);
  }
});

itemsRouter.post("/items/:sku/adjust", (req, res, next) => {
  try {
    const warehouseId = String(req.body.warehouseId || "wh-east");
    const delta = Number(req.body.delta);
    res.json(inventoryService.adjustStock(req.params.sku, warehouseId, delta));
  } catch (err) {
    next(err);
  }
});

itemsRouter.post("/items/:sku/reserve", (req, res, next) => {
  try {
    const warehouseId = String(req.body.warehouseId || "wh-east");
    const quantity = Number(req.body.quantity);
    const referenceId = String(req.body.referenceId || "order-default");
    const reservation = inventoryService.reserveStock(
      req.params.sku,
      warehouseId,
      quantity,
      referenceId
    );
    res.status(201).json(reservation);
  } catch (err) {
    next(err);
  }
});

itemsRouter.post("/reservations/:reservationId/release", (req, res, next) => {
  try {
    res.json(inventoryService.releaseReservation(req.params.reservationId));
  } catch (err) {
    next(err);
  }
});

itemsRouter.post("/transfers", (req, res, next) => {
  try {
    const transfer = inventoryService.transferStock(req.body);
    res.status(201).json(transfer);
  } catch (err) {
    next(err);
  }
});

itemsRouter.get("/alerts/low-stock", (req, res) => {
  const warehouseId = typeof req.query.warehouseId === "string" ? req.query.warehouseId : undefined;
  res.json(inventoryService.getLowStockAlerts(warehouseId));
});
