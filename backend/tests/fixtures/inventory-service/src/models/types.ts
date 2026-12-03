export interface Warehouse {
  id: string;
  name: string;
  region: string;
  active: boolean;
}

export interface SkuItem {
  sku: string;
  name: string;
  warehouseId: string;
  unitPriceUsd: number;
  onHand: number;
  reserved: number;
  reorderThreshold: number;
}

export interface Reservation {
  id: string;
  sku: string;
  warehouseId: string;
  quantity: number;
  referenceId: string;
  released: boolean;
}

export interface TransferRecord {
  id: string;
  sku: string;
  fromWarehouseId: string;
  toWarehouseId: string;
  quantity: number;
}

export interface WarehouseValuation {
  warehouseId: string;
  skuCount: number;
  totalUnits: number;
  totalValueUsd: number;
}

export class InventoryError extends Error {
  public readonly statusCode: number;

  constructor(message: string, statusCode = 400) {
    super(message);
    this.name = "InventoryError";
    this.statusCode = statusCode;
  }
}
