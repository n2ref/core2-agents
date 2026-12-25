---
name: core2-command-routing
description: "Определение файла, класса и метода Core2 по команде или задаче, где указаны модуль и его метод: CLI (core2/cli.php -m/--module и -a/--action), задача планировщика cron (module_id + module_method), watcher-сервис (command с -m/-a), worker-задача (Mod<Module>Worker + payload.worker, doBackground), а также события/подписчики. Use when пользователь даёт команду запуска, строку core2/cli.php, запись cron/watcher, вызов worker или говорит «команда с модулем и методом» и просит найти файл/класс/метод, который её обрабатывает."
---

# Определение файла и метода по команде (модуль + метод) в Core2

Скил помогает по команде/задаче, в которой указаны модуль и имя метода, сразу найти файл, класс и метод, который выполняется. Применяйте до чтения кода модуля, чтобы не искать наугад.

Источник истины — код конкретной установки: `core2/cli.php`, `core2/inc/classes/Cli.php`, `core2/inc/classes/CommonCli.php`, `mod/cron/v*/ModCronCli.php`, `mod/watcher/v*/ModWatcherCli.php`, `core2/inc/WorkerManager.php`, `core2/inc/classes/WorkerClient.php`, `core2/workers/*`, `core2/inc/classes/Emitter.php`. Версии могут отличаться — при расхождении сверяйтесь с проектом.

## Когда использовать

- Пользователь дал команду вида `php core2/cli.php -m <module> -a <method>` и просит найти, где она реализована.
- Указана задача cron (`module_id` + `module_method`) или watcher-сервис с `command`.
- Указан вызов worker (`$this->worker<Module>->doBackground('<method>', ...)`, `Mod<Module>Worker`) или core-worker (`Eventer`, `Logger`, `Workhorse`).
- Нужно понять, какой метод модуля обрабатывает событие/подписку `context`/`event`.

## Главное правило

Модуль и метод могут приходить из разных контуров, но сводятся к классам модуля:

| Команда / запись | Контур | Файл и метод |
|---|---|---|
| `php core2/cli.php -m <m> -a <a> [-p ...] [-s ...]` | CLI | `Mod<M>Cli.php::<a>()` |
| `php core2/cli.php --module <m> --action <a>` | CLI | тот же метод |
| cron: `module_id=<m>`, `module_method=<a>` | планировщик | `ModCronCli::runProcess()` → `Mod<M>Cli.php::<a>()` |
| watcher: `command` с `core2/cli.php -m <m> -a <a>` | сервис-менеджер | `Mod<M>Cli.php::<a>()`; описание в `Mod<M>Controller::getWatcherServices()` |
| `$this->worker<M>->doBackground('<a>', ...)` | Gearman/Workhorse | `Mod<M>Worker.php::<a>()` |
| `Eventer` / `Logger` / `Workhorse` | core worker | `core2/workers/Eventer.php::run()`, `Logger.php::run()`, `Workhorse.php::run()` |
| `Emitter` `context=<m>`, `event=<e>` | события | controllers с `Subscribe::listen($module_id, $event, $data)` |

## Шаг 1. Разобрать команду/задачу

1. Извлеките модуль и метод:
   - CLI: `-m`/`--module` → модуль, `-a`/`--action` → метод; `-p`/`--param` (может повторяться) — позиционные аргументы; `-s`/`--section` — секция `conf.ini`; `-c`/`--config` — путь к конфигу.
   - cron: поля `module_id` и `module_method` из `mod_cron_jobs` (в строке запуска встречается `-l "<module>_<method>"`).
   - watcher: подстрока `core2/cli.php ... -m <m> -a <a>` в `command`.
   - worker: класс `Mod<M>Worker` (имя Gearman-функции) + имя метода в `payload.worker` (в вызове `doBackground('<method>', ...)`).
2. Приведите имена: модуль в нижнем регистре, класс — `Mod` + `ucfirst(strtolower(<module>))` + суффикс (`Cli`/`Worker`); `admin` — особый случай.
3. Определите каталог модуля:
   - проектный: `mod/<module>/v<version>/`;
   - системный: `core2/mod/<module>/v<version>/`;
   - `admin`: всегда `core2/mod/admin/` (не регистрируется в `core_modules`);
   - активную версию ищем через таблицу `core_modules` (`version`, `is_system`, `visible`/`is_active`), не по принципу «последняя папка».

## Шаг 2. CLI (`core2/cli.php`)

1. Точка входа: `core2/cli.php` разбирает `getopt('c:m:a:p:s:h', [...])`, затем вызывает `(new Core2\Cli())->run($module, $action, $params)`.
2. Диспетчер: `core2/inc/classes/Cli.php::run()`:
   - `admin` → `core2/mod/admin/ModAdminCli.php`, класс `ModAdminCli`;
   - остальные → `mod/<module>/v<ver>/Mod<Module>Cli.php` (или `core2/mod/...` для системного), класс `Mod<Module>Cli`.
3. Метод — это **имя action как есть**, без префикса: `action_<a>` здесь НЕ используется. Он должен быть публичным методом класса (`public function <a>(...)`).
4. Проверки ядра: модуль установлен и активен; файл класса существует; метод есть в списке собственных методов класса (иначе «Cli method ... not found»).
5. Аргументы `-p` передаются в метод позиционно (`call_user_func_array([$instance, $action], $params)`); типы параметров объявлены в сигнатуре самого метода.
6. Модификатор `--section`/`-s` меняет секцию `conf.ini` (фактически `SERVER_NAME` конфигурации), а не модуль/метод.
7. Быстрый поиск: `grep -rn "function <method>" mod/<module>/ core2/mod/<module>/` и проверьте, что найденный файл — именно `Mod<Module>Cli.php`.

Примеры:
- `php core2/cli.php -m trade -a applyExchange -p 5` → `mod/trade/v1.0.0/ModTradeCli.php::applyExchange(int $exchange_id)`.
- `php core2/cli.php -m admin -a moduleMigrations -p orders` → `core2/mod/admin/ModAdminCli.php::moduleMigrations()`.

## Шаг 3. Задача планировщика cron

1. Задача хранится в таблице `mod_cron_jobs` (`module_id`, `module_method`); стандартные задачи модуля ищите в `mod/<module>/v<ver>/install/install.sql` (`INSERT INTO mod_cron_jobs`).
2. `ModCronCli::runJob()` запускает процесс:
   `php core2/cli.php -m cron -a runProcess -s "<section>" -p <job_id> -l "<module>_<method>" ...`
3. `ModCronCli::runProcess()` (`mod/cron/v*/ModCronCli.php`):
   - читает `module_id`, `module_method` из `mod_cron_jobs`;
   - находит каталог модуля (`core_modules`: системный/проектный, `admin` → `core2/mod/admin`);
   - подключает `Mod<Module>Cli.php` и вызывает `$class->{$module_method}()`.
4. Итог: `module_id=trade`, `module_method=watchOkxCalc` → `mod/trade/v1.0.0/ModTradeCli.php::watchOkxCalc()`.
5. Обратите внимание: в строке запуска фигурирует `-m cron -a runProcess`, но это только раннер; искомый метод определяется полями задачи.

## Шаг 4. Watcher-сервисы

1. `mod/watcher/v*/Classes/Index/Model::getServiceModules()` перебирает активные модули (`core_modules`), получает контроллер через `$this->mod<Module>` и, если у него есть публичный `getWatcherServices()`, забирает массив сервисов `name`, `title`, `command`, `restart_min`.
2. `ModWatcherCli::reloadServices()` сохраняет их в `mod_watcher_jobs`, а `ModWatcherCli::run()` запускает/перезапускает процессы по `command`.
3. Чтобы найти обработчик сервиса: откройте `Mod<Module>Controller::getWatcherServices()`, найдите нужный `name`/`command`, извлеките из `command` `-m <module> -a <method>` и перейдите к `Mod<Module>Cli::<method>()`.
4. Пример: сервис `calc_candles_okx` описан в `mod/trade/v1.0.0/ModTradeController.php::getWatcherServices()` с командой `core2/cli.php -m trade -a watchOkxCalc ...` → `mod/trade/v1.0.0/ModTradeCli.php::watchOkxCalc()`.

## Шаг 5. Worker-задачи (Gearman / Workhorse)

1. Куда падает вызов: магическое свойство `$this->worker<Module>` (`Db::__get`) возвращает `WorkerClient` с `module`; `doBackground('<workerMethod>', $data)` кладёт в workload поле `worker = <workerMethod>`, а имя Gearman-функции строит `getWorkerName()`:
   - для не-admin: `Mod<Module>Worker` (с префиксом каталога проекта);
   - для `Admin`: `Logger`, `Eventer` и т.п. (core workers).
2. Кто регистрирует воркеры: `core2/inc/WorkerManager.php` при старте `core2/worker.php` сканирует `core2/workers/*.php` и для каждого активного модуля ищет `mod/<module>/v<ver>/Mod<Module>Worker.php` (или в `core2/mod/...`), регистрируя его как `Workhorse` с привязкой модуля.
3. Диспетчеризация: `core2/workers/Workhorse.php::run()` читает `$workload->worker`, устанавливает контекст модуля и вызывает `$this->$action($job, $workload->payload)`. Значит метод — **точное имя из `worker`** в классе `Mod<Module>Worker extends Core2\Workhorse`.
4. Быстрый поиск: `grep -rn "doBackground(" mod/ core2/`, затем `grep -rn "function <method>" mod/<module>/v<ver>/Mod<Module>Worker.php`.
5. Core workers обрабатываются напрямую:
   - `Eventer` → `core2/workers/Eventer.php::run()`;
   - `Logger` → `core2/workers/Logger.php::run()`;
   - базовый `Workhorse` → `core2/workers/Workhorse.php::run()`.
6. Пример: `$this->workerProfile->doBackground('pushNewMessage', [...])` → `mod/profile/v2.2.0/ModProfileWorker.php::pushNewMessage($job, $payload)`.

## Шаг 6. События и подписчики

1. `Core2\Emitter::sync($module, $event_name, $data)` / `async(...)` рассылает событие подписчикам; `async` отправляет его через worker `Eventer`.
2. Подписчик — контроллер модуля, реализующий `\Core2\Subscribe` с методом `listen($module_id, $event, $data)`. `Emitter` сам находит все такие контроллеры активных модулей.
3. Если дан `context`/`module` и `event`: найдите обработчик через `grep -rn "function listen" mod/ core2/mod/`, затем в `listen()` найдите ветку `case '<event>'` — она может вызывать отдельный класс (например `classes/Events.php::loadTransactions()`).
4. Пример: событие `trade_load_token_transactions` → `ModTradeController::listen()` → `Core2\Mod\Trade\Events::loadTransactions()`.

## Шаг 7. Проверить и подтвердить

1. Убедитесь, что найденный метод публичный и находится в классе нужного контура (`Cli`, `Worker`, `Controller`), а не просто одноимённый.
2. Для CLI/cron проверьте, что модуль активен и видим в `core_modules`, а версия совпадает с установленной.
3. Для worker проверьте вызов `doBackground(...)` и имя метода; для cron — запись в `mod_cron_jobs`; для watcher — `getWatcherServices()`.
4. Частые ошибки: неверный префикс (`action_*` в CLI не используется), неактивный модуль, несуществующий публичный метод, неверная версия модуля, вызов worker не тому модулю (перепутан `$this->worker<Module>`).
