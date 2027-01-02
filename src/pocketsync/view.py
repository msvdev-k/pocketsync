from menucraft import MenuBar

from pocketsync.actions import (
    EmptyBundlesAction,
    ExportAction,
    ImportBundleAction,
    StatusAction,
)
from pocketsync.context import MAX_VISIBLE_BUNDLES, AppContext


def build_ui(ctx: AppContext) -> MenuBar:
    """Собирает дерево меню из изолированных классов действий."""
    menu_bar = MenuBar("Главное меню")

    # 1. Диагностика и статус
    menu_bar.add_action(StatusAction(ctx))
    menu_bar.add_separator()

    # 2. Подменю импорта пакетов
    import_menu = menu_bar.add_menu("Импорт изменений из пакета")
    import_menu.add_action(EmptyBundlesAction(ctx))

    for idx in range(MAX_VISIBLE_BUNDLES):
        import_menu.add_action(ImportBundleAction(ctx, slot_index=idx))

    # 3. Действия экспорта на флешку
    menu_bar.add_action(ExportAction(ctx, full=False))
    menu_bar.add_action(ExportAction(ctx, full=True))

    return menu_bar
