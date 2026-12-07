# Jar2Hmod

Конвертер Minecraft-модов (.jar: Fabric / Forge / NeoForge / датапаки) в универсальный мод-формат Horizon — `.hmod`.
Конвертация идёт целиком на GitHub Actions: ПК не нужен, достаточно телефона с браузером.

## Один файл — две платформы

Готовый `.hmod` работает на обеих версиях Horizon, отдельная сборка под каждую не нужна:

| Платформа | Куда ставить |
|---|---|
| **Horizon для ПК** (Windows / Linux / macOS) | положи `.hmod` в папку `horizon-mods/` рядом с игрой и включи мод в списке |
| **Sunrise / Starling (Android)** | Mods → File Manager → Import; Starling сам перепакует `.hmod` в свой формат `.smod` при импорте |

Контент одинаковый на обеих платформах: рецепты, теги, лут-таблицы, структуры, worldgen, текстуры, модели, предметы.

## Проверено

| Мод | Тип контента | Horizon ПК | Starling (Android) |
|---|---|---|---|
| Crafting+ 26.2 (Fabric) | рецепты, теги | — | работает |
| Trek B0.6 (датапак) | структуры, worldgen | — | работает |

Android-тесты: Starling 0.10.0-preview (ядро Sunrise). На ПК формат читается нативно, без перепаковки.

## Что делает конвертер

- Извлекает `assets/` и `data/` из `.jar`
- Приводит пути к формату 26.3: `recipes/` → `recipe/`, `loot_tables/` → `loot_table/`, `advancements/` → `advancement/`, `structures/` → `structure/`, `tags/items/` → `tags/item/` и т.д.
- Переносит override-файлы из namespace `minecraft` в namespace мода (иначе валидатор Horizon останавливает мод)
- Добавляет служебный предмет-маркер, чтобы мод распозновался как content mod
- Генерирует манифест `horizon-mod.toml` (api 0.2, namespaces)
- Пакует готовый `.hmod`

## Как пользоваться

1. Положи `.jar` мода в папку `input_jars/` (Add file → Upload files). Можно несколько сразу.
2. Actions → «Convert JAR to HMOD» → Run workflow (или просто commit в `input_jars/`).
3. Скачай артефакт `Compiled-HMOD.zip` и распакуй.
4. Установи `.hmod`:
   - **ПК:** в папку `horizon-mods/` установки Horizon;
   - **Android:** Starling → Mods → File Manager → Import.
5. Включи мод и создай **новый мир** — в старом мире worldgen-контент не появится.

## Ограничения

- Конвертируется только контент: рецепты, теги, лут, структуры, текстуры, модели.
- Java-логика мода (события, HUD, команды, кастомные механики) не переносится. Моды, которые держатся на коде (JEI, Sodium, Mouse Tweaks), работать не будут.
- Моды с зависимостями от Fabric API и подобных библиотек не поддерживаются: зависимость — это код.
- Override ванильных рецептов сохраняется как дополнительный рецепт в namespace мода, а не заменяет ванильный.

## Структура
.github/workflows/build.yml   пайплайн GitHub Actions
convert.py                    скрипт конвертации
input_jars/                   входные .jar
output_hmods/                 готовые .hmod (артефакты) 

## Roadmap

- [ ] Поддержка модов с кодом через WASM и SDK horizon-mod-api
- [ ] Разбор зависимостей (отделять content-зависимости от code-зависимостей)
- [ ] Автопроверка совместимости с текущей сборкой Horizon / Starling

## Заметки

Проект разрабатывается с телефона (GitHub Web + ZArchiver), без ПК.
