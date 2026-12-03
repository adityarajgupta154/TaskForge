import {
  InventoryError,
  Reservation,
  SkuItem,
  TransferRecord,
  Warehouse,
  WarehouseValuation,
} from "../models/types";
import { store } from "../store/memoryStore";

export function listWarehouses(): Warehouse[] {
  return Array.from(store.warehouses.values()).sort((a, b) => a.id.localeCompare(b.id));
}

export function getWarehouse(warehouseId: string): Warehouse {
  const warehouse = store.warehouses.get(warehouseId);
  if (!warehouse) {
    throw new InventoryError(`Warehouse '${warehouseId}' not found.`, 404);
  }
  return warehouse;
}

export function createWarehouse(input: { id: string; name: string; region: string }): Warehouse {
  const id = input.id.trim();
  if (!id || !input.name.trim()) {
    throw new InventoryError("Warehouse id and name are required.", 400);
  }
  if (store.warehouses.has(id)) {
    throw new InventoryError(`Warehouse '${id}' already exists.`, 409);
  }
  const created: Warehouse = {
    id,
    name: input.name.trim(),
    region: input.region.trim() || "us-east",
    active: true,
  };
  store.warehouses.set(id, created);
  return created;
}

export function listItems(warehouseId?: string): SkuItem[] {
  const all = Array.from(store.items.values());
  const filtered = warehouseId ? all.filter((item) => item.warehouseId === warehouseId) : all;
  return filtered.sort((a, b) => `${a.warehouseId}:${a.sku}`.localeCompare(`${b.warehouseId}:${b.sku}`));
}

export function getItem(sku: string, warehouseId: string): SkuItem {
  const item = store.items.get(store.keyFor(sku, warehouseId));
  if (!item) {
    throw new InventoryError(`SKU '${sku}' not found in warehouse '${warehouseId}'.`, 404);
  }
  return item;
}

export function createItem(input: {
  sku: string;
  name: string;
  warehouseId: string;
  unitPriceUsd: number;
  onHand: number;
  reorderThreshold?: number;
}): SkuItem {
  getWarehouse(input.warehouseId);
  const sku = input.sku.trim().toUpperCase();
  if (!sku || !input.name.trim()) {
    throw new InventoryError("SKU and item name are required.", 400);
  }
  if (input.unitPriceUsd < 0 || input.onHand < 0) {
    throw new InventoryError("Unit price and onHand must be non-negative.", 400);
  }
  const key = store.keyFor(sku, input.warehouseId);
  if (store.items.has(key)) {
    throw new InventoryError(`SKU '${sku}' already exists in warehouse '${input.warehouseId}'.`, 409);
  }
  const item: SkuItem = {
    sku,
    name: input.name.trim(),
    warehouseId: input.warehouseId,
    unitPriceUsd: input.unitPriceUsd,
    onHand: input.onHand,
    reserved: 0,
    reorderThreshold: input.reorderThreshold ?? 5,
  };
  store.items.set(key, item);
  return item;
}

export function availableQuantity(item: SkuItem): number {
  return item.onHand - item.reserved;
}

export function adjustStock(sku: string, warehouseId: string, delta: number): SkuItem {
  const item = getItem(sku, warehouseId);
  if (delta === 0) {
    throw new InventoryError("Adjustment delta must be non-zero.", 400);
  }
  const nextOnHand = item.onHand + delta;
  if (nextOnHand < item.reserved) {
    throw new InventoryError("Cannot reduce stock below currently reserved quantity.", 409);
  }
  item.onHand = nextOnHand;
  return item;
}

export function reserveStock(
  sku: string,
  warehouseId: string,
  quantity: number,
  referenceId: string
): Reservation {
  if (!Number.isInteger(quantity) || quantity <= 0) {
    throw new InventoryError("Reservation quantity must be a positive integer.", 400);
  }
  const item = getItem(sku, warehouseId);
  if (availableQuantity(item) < quantity) {
    throw new InventoryError("Insufficient available stock to reserve.", 409);
  }
  item.reserved += quantity;
  const reservation: Reservation = {
    id: store.nextReservationId(),
    sku: item.sku,
    warehouseId,
    quantity,
    referenceId: referenceId.trim() || "order-default",
    released: false,
  };
  store.reservations.set(reservation.id, reservation);
  return reservation;
}

export function releaseReservation(reservationId: string): Reservation {
  const reservation = store.reservations.get(reservationId);
  if (!reservation) {
    throw new InventoryError(`Reservation '${reservationId}' not found.`, 404);
  }
  if (reservation.released) {
    throw new InventoryError(`Reservation '${reservationId}' is already released.`, 409);
  }
  const item = getItem(reservation.sku, reservation.warehouseId);
  item.reserved = Math.max(0, item.reserved - reservation.quantity);
  reservation.released = true;
  return reservation;
}

export function transferStock(input: {
  sku: string;
  fromWarehouseId: string;
  toWarehouseId: string;
  quantity: number;
}): TransferRecord {
  if (!Number.isInteger(input.quantity) || input.quantity <= 0) {
    throw new InventoryError("Transfer quantity must be a positive integer.", 400);
  }
  getWarehouse(input.toWarehouseId);
  const srcItem = getItem(input.sku, input.fromWarehouseId);
  if (availableQuantity(srcItem) < input.quantity) {
    throw new InventoryError("Insufficient available stock in source warehouse.", 409);
  }
  srcItem.onHand -= input.quantity;
  const destKey = store.keyFor(srcItem.sku, input.toWarehouseId);
  const existingDest = store.items.get(destKey);
  if (existingDest) {
    existingDest.onHand += input.quantity;
  } else {
    store.items.set(destKey, {
      sku: srcItem.sku,
      name: srcItem.name,
      warehouseId: input.toWarehouseId,
      unitPriceUsd: srcItem.unitPriceUsd,
      onHand: input.quantity,
      reserved: 0,
      reorderThreshold: srcItem.reorderThreshold,
    });
  }
  const record: TransferRecord = {
    id: store.nextTransferId(),
    sku: srcItem.sku,
    fromWarehouseId: input.fromWarehouseId,
    toWarehouseId: input.toWarehouseId,
    quantity: input.quantity,
  };
  store.transfers.push(record);
  return record;
}

export function getLowStockAlerts(warehouseId?: string): SkuItem[] {
  return listItems(warehouseId).filter(
    (item) => availableQuantity(item) <= item.reorderThreshold
  );
}

export function getWarehouseValuation(warehouseId: string): WarehouseValuation {
  getWarehouse(warehouseId);
  const items = listItems(warehouseId);
  let totalUnits = 0;
  let totalValue = 0;
  for (const item of items) {
    totalUnits += item.onHand;
    totalValue += item.onHand * item.unitPriceUsd;
  }
  return {
    warehouseId,
    skuCount: items.length,
    totalUnits,
    totalValueUsd: Math.round(totalValue * 100) / 100,
  };
}
