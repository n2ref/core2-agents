---
name: core2-module-migrations
description: "Миграции модулей Core2 без повышения версии: файлы install/migrations/YYYY-MM-DD_HHMMSS_имя.php с анонимным классом-наследником Common (up/down) и CLI-команды moduleMigrations/moduleMigrate/moduleRollback. Use when adding DB schema or data changes to an installed Core2 module without changing its version."
---

# Миграции модулей Core2

## Расположение

Файлы миграций модуля: `mod/<module>/v<version>/install/migrations/`.

Для встроенного `admin`: `core2/mod/admin/install/migrations/`.

## Имя файла

`YYYY-MM-DD_HHMMSS_<любое_имя>.php`

Пример: `2026-12-20_154500_add_order_status.php`.

- Префикс даты и времени обязателен.
- Миграции применяются в порядке возрастания даты/времени.
- Идентификатор миграции — имя файла без `.php`.
- SQL-файлы не используются.

## Формат файла

Файл возвращает анонимный класс-наследник `\Common` с публичными методами `up()` и `down()`.

```php
<?php

return new class extends \Common {

    public function up(): void
    {
        $this->db->query("
            CREATE TABLE IF NOT EXISTS `mod_orders_order_status` (
                `id` int unsigned NOT NULL AUTO_INCREMENT,
                `order_id` int unsigned NOT NULL,
                `status` varchar(16) NOT NULL DEFAULT 'NEW',
                `date_created` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (`id`),
                KEY `order_id` (`order_id`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        ");
    }

    public function down(): void
    {
        $this->db->query("DROP TABLE IF EXISTS `mod_orders_order_status`");
    }
};
```

- SQL выполняется через `$this->db->query(...)`.
- Имена таблиц задаются явно: `mod_<module>_*` для обычного модуля, `core_*` для `admin`.
- `$this->module` в миграции не используется.
- В одном файле — один класс с `up()` и `down()`.
- `down()` должен откатывать изменения `up()`.
- Уже применённую миграцию изменять нельзя — добавляйте новый файл с более поздним временем.
- `up()`/`down()` желательно делать идемпотентными (`IF NOT EXISTS`, `IF EXISTS`).

## Применение и откат

```bash
# список миграций модуля и их статус
php core2/cli.php --module admin --action moduleMigrations --param <module>

# применить все не применённые миграции
php core2/cli.php --module admin --action moduleMigrate --param <module>

# откатить последнюю применённую миграцию
php core2/cli.php --module admin --action moduleRollback --param <module>
```

- Применяются только активные модули.
- Применение идёт последовательно по дате/времени; обходить не применённые более ранние миграции нельзя.
- Откат возможен только для последней применённой миграции.
- Факт применения хранится автоматически в таблице `core_modules_migrations`.
