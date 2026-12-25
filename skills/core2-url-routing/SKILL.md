---
name: core2-url-routing
description: "Определение точки входа Core2 по URL сайта: по ссылке вида index.php?module=<m>&action=<a>, index.php#module=..., /<module>/<action>/..., /api/<module>/v<version>/... или POST-сохранению формы определить, в какой файл, класс и метод ведёт адрес — контроллер, View, обработчик сохранения ModAjax, REST API (Mod*Api + Router), handler= или filehandler. Use when пользователь даёт адрес/ссылку сайта и просит понять, где это реализовано, какой файл/метод обрабатывает страницу, сохранение или API-запрос."
---

# Определение файла и метода по URL в Core2

Скил помогает по адресу сайта Core2 сразу найти точку входа: модуль, файл, класс и метод. Применяйте до чтения кода модуля, чтобы не искать наугад.

Источник истины — код конкретной установки: `core2/inc/classes/Init.php`, `core2/inc/classes/Router.php`, `core2/inc/classes/Api.php`, `core2/inc/classes/Routing/Router.php`, `core2/inc/classes/class.edit.php`. Версии Core2 могут отличаться — при расхождении сверяйтесь с проектом.

## Когда использовать

- Пользователь дал URL/ссылку (`https://host/index.php#module=...`, `/trade/okx/orders/table`, `index.php?module=...`) и спрашивает, где это лежит или какой метод это обрабатывает.
- Нужно понять, это страница контроллера, обработчик сохранения формы или API-метод модуля.
- Нужно перейти от URL к файлу/классу/методу перед правкой.

## Главное правило

В Core2 несколько независимых контуров маршрутизации. Сначала определите контур по форме URL, затем спуститесь до файла и метода.

| Форма адреса | Контур | Точка входа |
|---|---|---|
| `index.php?module=<m>&action=<a>` | UI-контроллер | `mod/<m>/v<ver>/Mod<M>Controller.php::action_<a>()` |
| `index.php#module=<m>&action=<a>` | тот же UI-контроллер | JS превращает `#` в `?`: запрос идёт на `index.php?module=<m>&action=<a>` |
| тот же URL c `&handler=<h>` | ручной диспетчер внутри action | код `action_<a>()` (часто `classes/.../Handler.php::<h>()`) |
| `POST` на URL страницы с xajax-функцией `saveX` | сохранение формы | `mod/<m>/v<ver>/ModAjax.php::axSave<X>()` |
| `/<m>/<a>` или `/<m>/<a>/<rest>` (и `/api/<m>/<a>/<rest>`) | современный REST API | `Mod<M>Api.php::action_<a>()` → `Core2\Routing\Router` → `Api/<Class>.php::<method>()` |
| `/api/<m>/v<ver>/<action>` или `/rest/<m>/v<ver>/<action>` | legacy веб-сервис | `Init::detectWebService()` → `ModWebserviceController::dispatchRest()` |
| `index.php?module=admin&action=<a>` | ядро | `core2/inc/CoreController.php::action_<a>()` |
| `module=sse` или `/sse` | SSE | `Core2\SSE::run()` |
| `filehandler=...` / `fileid=...` / `thumbid=...` | выдача файлов | `Init::fileAction()` → `Mod<M>Controller::action_filehandler()` |
| `/openapi/...` | OpenAPI | `Core2\OpenApi` |

## Шаг 1. Разобрать URL

1. Отделите хост и путь; параметры после `?` разберите в массив.
2. Хэш после `index.php#...` в Core2 — это тот же query: `core2/html/material/js/main.js` делает `url.replace('#', '?')` и отправляет GET `index.php?...`. Поэтому `index.php#module=trade&action=okx` и `index.php?module=trade&action=okx` — одна и та же точка входа.
3. Если путь после базового `DOC_PATH` состоит из 2+ сегментов, первый сегмент — модуль, второй — action, остальные — параметры (контур REST API). Сегмент `api` в начале отбрасывается: `/api/<m>/<a>/...` эквивалентен `/<m>/<a>/...`.
4. Если модуль не указан или `module=index`, ядро подставляет `admin`. Если не указан `action`, используется `index`.
5. `edit`, `tab`, `handler`, `data`, `page`, фильтры и прочие query-параметры — это НЕ отдельные маршруты: они разветвляют логику внутри найденного `action_*` метода. Читайте его код.

## Шаг 2. Найти каталог активной версии модуля

- Проектный модуль: `mod/<module>/v<version>/`.
- Системный модуль: `core2/mod/<module>/v<version>/`.
- Активная версия берётся из таблицы модулей (`core_modules`) через `Db::getModuleLocation()`; в репозитории может лежать несколько версий — правьте/читайте ту, что установлена, либо ту, где реально есть нужный маршрут.
- Имя класса модуля: `Mod` + `ucfirst(strtolower(<module>))` + суффикс (`Controller`, `Api`, `Cli`, `Worker`). Пример: модуль `trade` → `ModTradeController`, `ModTradeApi`, `ModTradeCli`.

## Шаг 3. UI-страница: `module` + `action`

1. Откройте `mod/<module>/v<version>/Mod<Module>Controller.php`.
2. Найдите метод `action_<action>()`. Если `action` не указан — `action_index()`.
3. Внутри метода найдите ветвление по параметрам URL (`$_GET['edit']`, `$_GET['tab']`, `$_GET['data']` и т.п.) и проследите, что вызывается дальше:
   - таблицы — `classes/<Entity>/View.php::getTable*()`;
   - формы — `getEdit*()`, `editTable`, `setSaveHandler(...)`;
   - модалки/частичные HTML — методы View, которые возвращают HTML по AJAX.
4. `$view` создаётся в самом action (например `new Trade\Okx\View()`); namespace и путь класса — в `autoload.php` модуля и `classes/`.
5. Если в action есть собственная диспетчеризация по `$_GET['handler']` (например `(new Crypto\Index\Handler())->runMethod($_GET['handler'])`), ищите метод с именем значения `handler` в указанном классе.
6. Если action не найден — проверьте, что субмодуль `module_action` зарегистрирован в `core_submodules` (иначе 404), и что запрос не уходит в другой контур маршрутизации.

Интерфейсы ядра дают стандартные action-методы контроллера:

- `\Core2\Switches` → `action_switch($resource, $field, $id, $value)`;
- `\Core2\Delete` → `action_delete($resource, $id)`;
- `\Core2\File` → `action_filehandler($context, $table, $id)`.

UI-переключатели/удаление таблиц могут идти не напрямую в модуль, а через `ModAdminApi` (`module=admin`), который затем вызывает эти методы контроллера модуля.

## Шаг 4. Сохранение формы: `ModAjax`

URL сохранения обычно совпадает с URL страницы формы (`index.php?module=...&action=...&edit=...`) — имя обработчика в адресе не видно, оно уходит в POST (xajax).

1. В методе View, который строит форму, найдите `$edit->setSaveHandler('saveFoo')`.
2. `editTable::setSaveHandler()` создаёт вызов `xajax_saveFoo(...)` (`core2/inc/classes/class.edit.php`).
3. Сервер (`Init::post()`) берёт имя функции `saveFoo`, добавляет префикс `ax` и `ucfirst` → вызывает `ModAjax::axSaveFoo($data)`.
4. Файл обработчика: `mod/<module>/v<version>/ModAjax.php`, класс `ModAjax extends ajaxFunc`.
5. Если форма отправляется не через xajax, а обычным POST, ищите обработку `$_POST` прямо в `action_<action>()` контроллера.
6. Дополнительно проверьте `beforeSaveArr` / `xajax_` в PHP и JS: перед сохранением могут вызываться другие xajax-методы.

Поиск по коду: `grep -rn "setSaveHandler" mod/<module>/`, затем `grep -rn "function ax" mod/<module>/v<ver>/ModAjax.php`.

## Шаг 5. REST API модуля

### Современный контур (`/<module>/<action>/...`)

1. `Core2\Router::routeParse()` при глубине пути > 1 кладёт первый сегмент в `route['api']` (фактически имя модуля), второй — в `route['action']`. Префикс `api/` отбрасывается.
2. `Init::dispatch()` → `Core2\Api::dispatchApi()` подключает `mod/<module>/v<version>/Mod<Module>Api.php` и вызывает `action_<action>()`.
3. Внутри `action_<action>()` найдите `new \Core2\Routing\Router('/<module>/<action>', [...])` и `$this->runRouter($router)`.
4. В карте маршрутов найдите путь (с учётом параметров `{name}`) и HTTP-метод (`get`/`post`/`put`/`patch`/`delete`). Значение `[Api\Class::class, 'method']` указывает файл `Api/<Class>.php` и метод `method()`.
5. `Api/schema.json` модуля дублирует описание этих маршрутов (OpenAPI) — удобно для сверки.

Пример: `GET /trade/okx/orders/table?inst_id=BTC`
→ `ModTradeApi::action_okx()` → `Router('/trade/okx')` → путь `/orders/table`, метод `get`
→ `mod/trade/v1.0.0/Api/Okx.php::getTableOrders()`.

### Legacy веб-сервис (`/api/<module>/v<ver>/...`, `/rest/...`, SOAP)

- `/api/<module>/v<version>/<action>` и `/rest/<module>/v<version>/<action>` ловит `Init::detectWebService()` и передаёт в `ModWebserviceController::dispatchRest()` → протокол `Rest`.
- `/soap/<module>/v<version>/wsdl.xml|service.php`, `wsdl_<module>.xml`, `ws_<module>.php` → `dispatchSoap()`.
- Этот контур помечен в ядре как `@deprecated`; точку входа ищите в REST-контроллере модуля (через `mod/webservice/v*/classes/protocols/Rest.php::getRest()`).

## Шаг 6. API администратора и специальные маршруты

- `module=admin` в UI → `core2/inc/CoreController.php::action_<a>()` (при `$this->auth->MOBILE` — `MobileController`).
- `module=admin` в API (`/api/admin/<action>` или `/admin/<action>`) → `core2/mod/admin/ModAdminApi.php::action_<a>()`.
- `module=sse` / путь `/sse` → `Core2\SSE`.
- `filehandler`/`fileid`/`thumbid` → `Init::fileAction()`; если контроллер модуля реализует `\Core2\File`, вызывается `action_filehandler()`, иначе `CoreController::fileHandler()`.
- `apikey`/`Core2-Apikey`/Bearer-токены не меняют файл назначения, но определяют авторизацию запроса в `Init`.

## Шаг 7. Проверить и подтвердить

1. Убедитесь, что найденный метод существует и именно он вызывает `action_<action>`/`runRouter`/`ax*`.
2. Проверьте, откуда фронтенд реально отправляет запрос: ищите в `assets/**/*.js` вызовы `load(`, `$.ajax`, `$.get`, `$.post`, `fetch(`, `_baseUrl` — там видны точный путь, HTTP-метод и параметры.
3. Сверьте параметры из URL с разбором в коде (`$_GET`, `$this->request->getQuery()`, `$request->getBodyJson()`).
4. Для API проверьте HTTP-метод: один путь может вести в разные методы (`get`/`post`/`delete`).
5. Если адрес не находится в `mod/<module>/`, проверьте `core2/mod/<module>/`, а также что модуль активен и видим в `core_modules`/`core_submodules` — иначе ядро вернёт 404.

## Быстрые примеры

- `https://pvt-service.pro/index.php#module=trade&action=okx` → `mod/trade/v1.0.0/ModTradeController.php::action_okx()`; при `edit=<id>` → `classes/Okx/View.php::getEditToken()`, сохранение формы `setSaveHandler('saveOkx')` → `ModAjax.php::axSaveOkx()`; таблица токенов по умолчанию → `classes/Okx/View.php::getTableTokens()`.
- `index.php?module=crypto&action=index&handler=saveMaxSupplyUser` → `ModCryptoController::action_index()` видит `$_GET['handler']` → `classes/Index/Handler.php::saveMaxSupplyUser()`.
- `GET /graph/index/graph` → `ModGraphApi::action_index()` → `Router('/graph/index')` → `Api/Index.php::getGraph()`.
- `GET /trade/exchanges/container/OKX/enums` → `ModTradeApi::action_exchanges()` → `Router('/trade/exchanges')` → `Api/Exchanges.php::getEnums()`.
- `POST /trade/tbot/save` → `ModTradeApi::action_tbot()` → `Router('/trade/tbot')`, `/save` post → `Api/Tbot.php::saveArchive()`.
