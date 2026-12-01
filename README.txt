HAZARD STUDIO — исправленный комплект для Bothost

Файлы:
- Dockerfile — собственный запуск без автоматической http_wrapper.py от Bothost.
- main.py — одновременно запускает FastAPI-сайт/API и Telegram-бота.
- server.py — API, база SQLite, лицензии и загрузка материалов.
- bot.py — Telegram-бот, заявки и выдача ключей.
- index.html — сайт и панель владельца.
- requirements.txt — зависимости.

ПОЧЕМУ ИСПРАВЛЕНО:
Ранее Bothost запускал свой http_wrapper.py на порту 3000, а main.py пытался
запустить второй сервер на том же порту. Теперь Dockerfile задаёт собственную
команду запуска: python main.py. Поэтому один Uvicorn обслуживает сайт/API,
а бот запускается параллельно в том же процессе.

НАСТРОЙКА BOTHOST:
1. Загрузите все файлы из этого архива в корень Git-репозитория.
2. Важно: Dockerfile должен лежать в корне репозитория и называться именно Dockerfile.
3. В переменных окружения Bothost укажите:
   BOT_TOKEN=токен_от_BotFather
   ADMIN_IDS=ID_первого_админа,ID_второго_админа
   ADMIN_SECRET=длинный_случайный_секрет
   SITE_URL=https://hazardstudio.tech
   API_URL=https://hazardstudio.tech
   SUPPORT_USERNAME=HazardSell
   CHANNEL_USERNAME=RamazanHazard
   HOST=0.0.0.0
   PORT=3000
4. Если Bothost предлагает выбор команды запуска, используйте Dockerfile / CMD из Dockerfile.
   Не запускайте отдельно http_wrapper.py и не запускайте второй сервер на порту 3000.
5. Пересоберите и перезапустите бота.

ПРОВЕРКА:
Откройте https://hazardstudio.tech/health — должен вернуться JSON со статусом ok.
Откройте https://hazardstudio.tech/ — должна открыться главная страница Hazard Studio.
Затем отправьте /start Telegram-боту.

ЕСЛИ ОШИБКА ПОВТОРИТСЯ:
Посмотрите логи сборки. Если в них снова есть строка
"COPY ... /opt/bothost/http_wrapper.py" или запуск
"python /opt/bothost/http_wrapper.py", значит Bothost не использовал Dockerfile
из репозитория. В таком случае нужно включить сборку по Dockerfile в настройках
проекта или обратиться в поддержку Bothost с просьбой отключить автогенерацию
http_wrapper.py для этого проекта.

БЕЗОПАСНОСТЬ:
Не публикуйте BOT_TOKEN и ADMIN_SECRET. Не добавляйте реальные секреты в GitHub.
Устройство определяется по ID браузера в localStorage, а не по аппаратному ID.
