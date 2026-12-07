"""Todo list entity for AU Grocery Compare."""

from __future__ import annotations

from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import GroceryCompareCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the AU Grocery Compare todo list entity."""
    coordinator: GroceryCompareCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([AuGroceryTodoListEntity(coordinator)])


class AuGroceryTodoListEntity(CoordinatorEntity[GroceryCompareCoordinator], TodoListEntity):
    """Home Assistant Todo list synced 1:1 with AU Grocery Compare."""

    _attr_supported_features = (
        TodoListEntityFeature.CREATE_TODO_ITEM
        | TodoListEntityFeature.UPDATE_TODO_ITEM
        | TodoListEntityFeature.DELETE_TODO_ITEM
    )

    def __init__(self, coordinator: GroceryCompareCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry.entry_id}_todo"
        self._attr_name = coordinator.list_name

    @property
    def todo_items(self) -> list[TodoItem]:
        """Return shopping items mapped 1:1 to Home Assistant TodoItems."""
        return [
            TodoItem(
                uid=item.uid,
                summary=item.name,
                status=(TodoItemStatus.COMPLETED if item.bought else TodoItemStatus.NEEDS_ACTION),
            )
            for item in self.coordinator.store.items
        ]

    async def async_create_todo_item(self, item: TodoItem) -> None:
        """Create a new grocery item from HA todo service or Assist."""
        if not item.summary:
            return
        await self.coordinator.async_add_item(item.summary)

    async def async_update_todo_item(self, item: TodoItem) -> None:
        """Rename or mark bought/unbought from HA todo service."""
        if not item.uid:
            return
        if item.summary is not None:
            await self.coordinator.async_update_item(item.uid, name=item.summary)
        if item.status is not None:
            bought = item.status == TodoItemStatus.COMPLETED
            await self.coordinator.async_toggle_bought(item.uid, bought=bought)

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        """Delete one or more items from the shopping list."""
        for uid in uids:
            await self.coordinator.async_remove_item(uid)
