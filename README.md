# Сервис управления конференциями

Нужны Docker и Docker Compose v2. Все команды выполняйте из корня проекта.

## Подготовка

Если файла `.env` ещё нет, создайте его из шаблона.

```sh
cp .env.example .env
```

В `.env` задайте разные пароли длиной от 12 символов для `POSTGRES_PASSWORD`, `APP_DB_PASSWORD`, `REPORT_DB_PASSWORD` и `DEMO_PASSWORD`.

## Запуск

```sh
docker compose up -d --build api
```

Миграции применяются автоматически. По умолчанию [Swagger UI](http://127.0.0.1:8000/docs) доступен на порту 8000. [Проверить готовность API](http://127.0.0.1:8000/health/ready).

Чтобы добавить демоданные, выполните `docker compose run --rm --build seed`.

## Тесты

```sh
docker compose run --rm --build test
```

Тесты используют отдельную базу `conference_test`.

## Бенчмарк

```sh
docker compose run --rm --build benchmark
```

В базе `conference_benchmark` сравниваются запросы до и после создания четырёх индексов. По умолчанию используются 100 000 регистраций и 7 повторов. Результаты перезаписываются в [artifacts/benchmark.md](artifacts/benchmark.md), подробные замеры и планы запросов — в `artifacts/*.json`.

## Остановка

```sh
docker compose --profile '*' down
```

Данные основной базы и бенчмарка сохраняются.

## Полное удаление приложения и баз данных

**Внимание!** Команда удаляет контейнеры, образы сервисов и тома `postgres_data` и `benchmark_data`. Все данные основной базы и базы бенчмарка будут потеряны. При следующем запуске базы создадутся с нуля.

```sh
docker compose --profile '*' down --rmi all -v
```
