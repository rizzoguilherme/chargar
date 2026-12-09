"""Estoque simples em memória, usado na tarefa t3 do benchmark F3."""


class Inventory:
    """Quantidade de cada item em estoque."""

    def __init__(self) -> None:
        """Cria um estoque vazio."""
        self._items: dict[str, int] = {}

    def add(self, name: str, quantity: int) -> None:
        """Soma `quantity` unidades de `name`; quantidade menor que 1 levanta `ValueError`."""
        if quantity < 1:
            raise ValueError("quantidade deve ser positiva")
        self._items[name] = self._items.get(name, 0) + quantity

    def remove(self, name: str, quantity: int) -> None:
        """Retira `quantity` unidades; sem saldo suficiente ou quantidade inválida levanta `ValueError`."""
        if quantity < 1:
            raise ValueError("quantidade deve ser positiva")
        if self._items.get(name, 0) < quantity:
            raise ValueError("saldo insuficiente")
        self._items[name] -= quantity
        if self._items[name] == 0:
            del self._items[name]

    def total(self) -> int:
        """Soma das unidades de todos os itens."""
        return sum(self._items.values())

    def low_stock(self, limit: int) -> list[str]:
        """Nomes dos itens com menos de `limit` unidades, em ordem alfabética."""
        return sorted(name for name, qty in self._items.items() if qty < limit)
