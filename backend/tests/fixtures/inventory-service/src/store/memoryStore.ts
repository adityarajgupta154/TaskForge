import { Reservation, SkuItem, TransferRecord, Warehouse } from "../models/types";

export interface MemoryStoreState {
  warehouses: Map<string, Warehouse>;
  items: Map<string, SkuItem>;
  reservations: Map<string, Reservation>;
  transfers: TransferRecord[];
  reservationSeq: number;
  transferSeq: number;
}

function itemKey(sku: string, warehouseId: string): string {
  return `${warehouseId}::${sku.toUpperCase()}`;
}

export class MemoryStore {
  public readonly warehouses = new Map<string, Warehouse>();
  public readonly items = new Map<string, SkuItem>();
  public readonly reservations = new Map<string, Reservation>();
  public readonly transfers: TransferRecord[] = [];
  private reservationSeq = 1;
  private transferSeq = 1;

  constructor() {
    this.reset(true);
  }

  public keyFor(sku: string, warehouseId: string): string {
    return itemKey(sku, warehouseId);
  }

  public nextReservationId(): string {
    const id = `res-${this.reservationSeq}`;
    this.reservationSeq += 1;
    return id;
  }

  public nextTransferId(): string {
    const id = `trf-${this.transferSeq}`;
    this.transferSeq += 1;
    return id;
  }

  public reset(seed = true): void {
    this.warehouses.clear();
    this.items.clear();
    this.reservations.clear();
    this.transfers.length = 0;
    this.reservationSeq = 1;
    this.transferSeq = 1;

    if (!seed) {
      return;
    }

    this.warehouses.set("wh-east", {
      id: "wh-east",
      name: "US East Fulfillment",
      region: "us-east",
      active: true,
    });
    this.warehouses.set("wh-west", {
      id: "wh-west",
      name: "US West Hub",
      region: "us-west",
      active: true,
    });

    const initialItems: SkuItem[] = [
      {
        sku: "SKU-KB-01",
        name: "Mechanical Keyboard",
        warehouseId: "wh-east",
        unitPriceUsd: 129.99,
        onHand: 25,
        reserved: 5,
        reorderThreshold: 10,
      },
      {
        sku: "SKU-MS-02",
        name: "Ergonomic Mouse",
        warehouseId: "wh-east",
        unitPriceUsd: 59.5,
        onHand: 8,
        reserved: 0,
        reorderThreshold: 10,
      },
      {
        sku: "SKU-KB-01",
        name: "Mechanical Keyboard",
        warehouseId: "wh-west",
        unitPriceUsd: 129.99,
        onHand: 12,
        reserved: 2,
        reorderThreshold: 8,
      },
    ];

    for (const item of initialItems) {
      this.items.set(itemKey(item.sku, item.warehouseId), item);
    }
  }
}

export const store = new MemoryStore();

export function resetStore(seed = true): void {
  store.reset(seed);
}
