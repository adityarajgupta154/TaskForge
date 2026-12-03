"""Deterministic in-memory storage backend for Shop API."""

from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.models.cart import CartItem
from app.models.order import Order
from app.models.product import Product
from app.models.user import User


def fixed_now() -> datetime:
    """Return current UTC timestamp."""
    return datetime.now(timezone.utc)


@dataclass
class InMemoryStore:
    """Thread-local/process-local store for products, users, carts, and orders."""

    products: dict[str, Product] = field(default_factory=dict)
    users: dict[str, User] = field(default_factory=dict)
    carts: dict[str, dict[str, CartItem]] = field(default_factory=dict)
    orders: dict[str, Order] = field(default_factory=dict)
    _counters: dict[str, int] = field(
        default_factory=lambda: {"prod": 0, "user": 0, "order": 0}
    )

    def next_id(self, prefix: str) -> str:
        """Generate a deterministic sequential identifier for a resource type."""
        current = self._counters.get(prefix, 0) + 1
        self._counters[prefix] = current
        return f"{prefix}-{current:04d}"


def _seed_defaults(store: InMemoryStore) -> None:
    """Populate deterministic catalog and sample users."""
    now = datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc)
    default_products = [
        Product(
            id=store.next_id("prod"),
            sku="KB-MECH-01",
            name="Mechanical Keyboard",
            description="Compact 75% tactile mechanical keyboard",
            category="electronics",
            price=89.00,
            stock=25,
            active=True,
            created_at=now,
        ),
        Product(
            id=store.next_id("prod"),
            sku="MS-WIRE-02",
            name="Wireless Ergonomic Mouse",
            description="Low-latency dual-mode mouse",
            category="electronics",
            price=45.00,
            stock=40,
            active=True,
            created_at=now,
        ),
        Product(
            id=store.next_id("prod"),
            sku="MG-CER-03",
            name="Ceramic Coffee Mug",
            description="Matte black 12oz studio mug",
            category="home",
            price=18.50,
            stock=60,
            active=True,
            created_at=now,
        ),
        Product(
            id=store.next_id("prod"),
            sku="NB-DOT-04",
            name="Dot Grid Notebook",
            description="Hardcover A5 120gsm notebook",
            category="stationery",
            price=14.00,
            stock=100,
            active=True,
            created_at=now,
        ),
    ]
    for product in default_products:
        store.products[product.id] = product

    default_user = User(
        id=store.next_id("user"),
        email="alice@example.com",
        full_name="Alice Mercer",
        tier="standard",
        shipping_address="100 Market St, San Francisco, CA 94105",
        created_at=now,
    )
    store.users[default_user.id] = default_user


store = InMemoryStore()
_seed_defaults(store)


def reset_store(*, seed: bool = True) -> InMemoryStore:
    """Reset all in-memory collections to a clean deterministic state."""
    store.products.clear()
    store.users.clear()
    store.carts.clear()
    store.orders.clear()
    store._counters = {"prod": 0, "user": 0, "order": 0}
    if seed:
        _seed_defaults(store)
    return store
