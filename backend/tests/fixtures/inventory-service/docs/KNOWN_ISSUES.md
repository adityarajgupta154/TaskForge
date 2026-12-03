# Known Imperfections (Baseline Notes)

1. `transferStock` in `src/services/inventoryService.ts` does not reject transfers where `fromWarehouseId === toWarehouseId`.
2. `getWarehouseValuation` rounds total value with `Math.round(raw * 100) / 100` using IEEE-754 floats instead of integer cents arithmetic.
3. `adjustStock` accepts decimal deltas (e.g. `1.5`) when non-integer quantities are supplied in JSON payloads.
