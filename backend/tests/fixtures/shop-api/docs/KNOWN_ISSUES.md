# Known Imperfections (Hidden From Generator)

This file documents intentional small bugs and validation gaps in `shop-api`
so benchmark evaluators know what realistic bug-fix and hardening tasks exist:

1. **Tax Rounding Precision (`app/services/pricing.py`)**
   - `calculate_tax` uses binary `float` multiplication with Python's built-in `round(..., 2)` (round-half-to-even), causing half-cent edge cases such as `1.005 -> 1.0` instead of `1.01` (`Decimal` with `ROUND_HALF_UP`).
2. **Missing Quantity & Price Bounds (`app/models/cart.py`, `app/services/cart_service.py`, `app/models/product.py`)**
   - `CartItemCreate` and `add_item_to_cart` only check whether `quantity > product.stock`, allowing zero or negative quantities (`quantity <= 0`) to reduce cart subtotals and bypass stock limits.
   - `ProductCreate` does not reject negative prices or negative initial stock.
3. **Non-Atomic Checkout Stock Decrement (`app/services/order_service.py`)**
   - `checkout_cart` decrements `product.stock` item-by-item before verifying all cart items have sufficient stock, leaving earlier products mutated if a later item fails validation.
