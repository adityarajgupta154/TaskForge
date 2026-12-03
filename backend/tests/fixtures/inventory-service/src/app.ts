import express, { NextFunction, Request, Response } from "express";
import { InventoryError } from "./models/types";
import { itemsRouter } from "./routes/items";
import { warehousesRouter } from "./routes/warehouses";

export function createApp() {
  const app = express();
  app.use(express.json());

  app.get("/health", (_req: Request, res: Response) => {
    res.json({ status: "ok", service: "inventory-service" });
  });

  app.use(warehousesRouter);
  app.use(itemsRouter);

  app.use((err: unknown, _req: Request, res: Response, _next: NextFunction) => {
    if (err instanceof InventoryError) {
      res.status(err.statusCode).json({ error: err.message });
      return;
    }
    res.status(500).json({ error: "Internal server error" });
  });

  return app;
}

export const app = createApp();
