# ЛР8. Наблюдаемость, диагностика и выпуск

## Изменение и критерии приёмки

Задача [#25](https://github.com/Silf-daytoday/DevOps/issues/25) расширяет `/health`. Существующие клиенты сохраняют доступ к `status` и прежним HTTP-кодам. Новый объект `components` указывает состояние PostgreSQL. При отказе сервер возвращает HTTP 500 и `components.database=unavailable`. `/version` остаётся доступен, пока запущен сам процесс Flask.

Запись приложения содержит UTC-время, уровень, тип события, результат, шаблон маршрута, идентификатор запроса, HTTP-код и длительность. Идентификатор генерирует сервер и возвращает в `X-Request-ID`. Логирование использует явно заданные поля. Тело, заголовки, query string, исходный путь неизвестного маршрута, текст исключения и значения переменных окружения в события не передаются. Стандартный access log Gunicorn заменяется структурированным событием Flask.

## Компоненты наблюдаемости

- Prometheus собирает метрики Flask и Linux. Blackbox Exporter независимо проверяет HTTP `/health`.
- `devops_http_requests_total` разбит по методу, шаблону маршрута и статусу. `devops_http_request_duration_seconds` хранит распределение времени ответа. Метрики объединяют данные двух Gunicorn workers.
- `devops_app_running` показывает наличие экспортирующего процесса. `probe_success` показывает готовность приложения с учётом PostgreSQL. Эти показатели могут различаться при падении БД.
- `devops_grades_created_total` увеличивается после фактического сохранения оценки через веб-форму или API. Диаграмма показывает число добавленных оценок за последние 10 минут. Метки с ФИО, идентификаторами студентов и вводом пользователя отсутствуют.
- Node Exporter предоставляет CPU, память и свободное место корневой файловой системы. Grafana автоматически загружает источник Prometheus и панель `devops-lr8`.
- `DevOpsApplicationUnavailable` переходит в `firing` после 30 секунд неуспешной проверки. `DevOpsHostLowDisk` срабатывает после двух минут ниже 10% свободного места. Оба правила видны на странице Alerts в Prometheus.

## Запуск отдельного учебного окружения

На Ubuntu с Docker Compose, из корня репозитория:

```bash
umask 077
install -d -m 700 monitoring/secrets
for secret in postgres_password db_password session_key grafana_admin_password; do
  file="monitoring/secrets/$secret"
  if [ ! -s "$file" ]; then openssl rand -hex 32 > "$file"; fi
  chmod 0444 "$file"
done
docker compose -p devops-lr8-demo -f monitoring/compose.demo.yaml build app
docker compose -p devops-lr8-demo -f monitoring/compose.demo.yaml up -d --wait --no-build
OBS_APP_NETWORK=devops-lr8-demo docker compose -p devops-lr8-observability -f monitoring/compose.yaml up -d
```

Для APP ВМ staging используют тот же `monitoring/compose.yaml` и сеть по умолчанию `devops-lr6-staging`. Секрет Grafana создаётся отдельно для каждой установки. Закрытый каталог с режимом `0700` ограничивает доступ с хоста. Compose подключает нужный файл в контейнер. Для повторного запуска сохраняйте первоначальные секреты и тома.

На Windows откройте туннель к учебной ВМ и оставьте терминал открытым:

```powershell
ssh -N -L 13000:127.0.0.1:13000 -L 19090:127.0.0.1:19090 -L 15008:127.0.0.1:15008 clear@192.168.40.143
```

Откройте Grafana на `http://127.0.0.1:13000/d/devops-lr8` и Prometheus на `http://127.0.0.1:19090/alerts`. Пользователь Grafana — `admin`. Пароль берётся из файла `monitoring/secrets/grafana_admin_password` в установленном каталоге. Введите его в браузере без демонстрации содержимого файла. У учебного приложения порт 15008, у существующего стенда ЛР №7 порт 5000.

## Диагностика и восстановление

Проверка отказа выполняется в отдельном проекте `devops-lr8-demo` на учебной ВМ. Из корня установленного проекта:

```bash
sudo docker compose -p devops-lr8-demo -f monitoring/compose.demo.yaml ps
curl -sS -i http://127.0.0.1:15008/health
sudo docker compose -p devops-lr8-demo -f monitoring/compose.demo.yaml stop db
curl -sS -i http://127.0.0.1:15008/health
sudo docker compose -p devops-lr8-demo -f monitoring/compose.demo.yaml logs --tail=40 app
```

Сохраните из ответа HTTP-код, состояние БД и `X-Request-ID`. Найдите этот ID в логе `database_health`. Через 30–50 секунд в Prometheus должны быть `probe_success=0` и активное правило об отказе. Сам `/metrics` может оставаться доступен.

```bash
sudo docker compose -p devops-lr8-demo -f monitoring/compose.demo.yaml start db
curl -sS -i http://127.0.0.1:15008/health
```

Дождитесь `HTTP 200`, `components.database=ok`, `probe_success=1` и исчезновения активного оповещения. При проблеме проверьте `docker compose … logs db` и `df -h /`. Для проверки нехватки места используйте тест правила Prometheus с синтетическими значениями. Для сбоя памяти посмотрите `docker stats --no-stream` и статус `OOMKilled` проблемного контейнера. Для проверки защиты от утечки используйте синтетическое значение из автотеста.

## Барьеры перед выпуском

Локальный `make verify` проверяет качество, тесты, миграции, резервное копирование, контролируемые мутации и контейнерную конфигурацию. `make observability-check` выполняет валидацию обоих Compose-файлов и Prometheus, затем тестирует правила отказа, восстановления и заполнения диска. В CI эта команда входит в обязательный job Container Checks. Регрессионный тест отказа БД проверяет, что ответ указывает компонент, а лог связывается с ответом по идентификатору и исключает секреты.

После учебного инцидента в Container Checks добавлен проверочный запуск `monitoring/smoke-check.sh`. Он поднимает изолированное окружение, останавливает его PostgreSQL, сверяет HTTP 500, название компонента и идентификатор запроса с журналом, затем поднимает БД и ждёт HTTP 200. Так CI проверяет сценарий с настоящими контейнерами перед публикацией.

Далее изменение проходит PR и согласование владельца кода. GitHub Actions строит и сканирует образ, публикует его по SHA после успеха обязательных проверок в `main` и проверяет staging. Файлы мониторинга включены в `CODEOWNERS`.

## Состояние до и после выпуска

| Этап | Наблюдение |
|---|---|
| Staging до выпуска ЛР8 | `/version` → `0.7.0`, `/health` → HTTP 200 и `status=ok`, `/metrics` → HTTP 404. |
| Staging после выпуска ЛР8 | `/version` → `0.8.0`, `/health` → HTTP 200 и `components.database=ok`, `/metrics` и главная страница → HTTP 200. Prometheus собирает метрики приложения и Linux, `probe_success=1`. Grafana доступна. |

[Релиз v0.8.0](https://github.com/Silf-daytoday/DevOps/tree/v0.8.0) и [пайплайн main](https://github.com/Silf-daytoday/DevOps/actions/runs/48155526820). Образ staging опубликован как `jarawaras/devops-app:3323b7c8abd2161ee8150635df0d97f6af9df1d3`.

На staging мониторинг установлен в `/opt/devops-lr8-monitoring`. Для просмотра с Windows откройте туннель к серверу приложения:

```powershell
ssh -N -L 13000:127.0.0.1:13000 -L 19090:127.0.0.1:19090 -L 15006:127.0.0.1:15006 server@192.168.40.135
```

Grafana использует порт 13000, Prometheus — 19090, приложение staging — 15006. В браузере откройте `http://127.0.0.1:13000/d/devops-lr8`.

8 декабря 2026 года на `192.168.40.143` проверены восемь панелей Grafana, три активные цели Prometheus и полный инцидент. При остановке учебной PostgreSQL `/health` вернул HTTP 500 и `database=unavailable`. Событие `database_health` указало `OperationalError`, а оповещение стало `firing`. После старта PostgreSQL вернулись HTTP 200 и состояние `inactive`. Тесты правил Prometheus и полный `make verify` прошли.
