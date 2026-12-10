from django.apps import AppConfig


class OrdersConfig(AppConfig):
    name = "apps.tenant.orders"
    label = "orders"
    verbose_name = "Orders and kitchen"

    def ready(self) -> None:
        # Edge cases S5 and S6: an outlet with open orders can't be deactivated, and a
        # table with an open order can't be removed.
        from apps.tenant.orders import guards

        guards.install()
