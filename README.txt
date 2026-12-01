HAZARD STUDIO — исправленный комплект для Bothost

Состав:
- Dockerfile
- main.py
- server.py
- bot.py
- index.html
- requirements.txt
- Token.env

Что исправлено:
1. notify_admins теперь принимает parse_mode, поэтому устранена ошибка
   "unexpected keyword argument 'parse_mode'".
2. Добавлен server.py: FastAPI, SQLite, выпуск/активация лицензий,
   каталог, загрузка файлов и /health.
3. Бот удаляет старый webhook перед polling и использует локальную блокировку,
   чтобы две копии внутри одного контейнера не запускали polling одновременно.
4. Домен уже установлен: https://hazardstudio.tech.

ВАЖНО ПЕРЕД ЗАПУСКОМ:
1. Откройте Token.env и замените BOT_TOKEN на настоящий токен от @BotFather.
   Я не могу создать токен Telegram за вас.
2. Если Bothost предоставляет переменные окружения в панели, внесите туда те же
   значения из Token.env (особенно BOT_TOKEN и ADMIN_SECRET).
3. Не публикуйте Token.env в открытом GitHub. Добавьте Token.env в .gitignore
   или задайте переменные в панели Bothost.
4. В Bothost должна работать только ОДНА реплика/копия этого бота с данным токеном.
   Остановите старые экземпляры и проверьте, что тот же BOT_TOKEN не запущен
   на другом хостинге, телефоне или компьютере. Локальная блокировка не может
   остановить второй сервер на другом узле.
5. Сборка должна использовать Dockerfile из корня репозитория и команду
   CMD ["python", "main.py"]. Не запускайте отдельно второй polling-процесс.

Проверка:
- https://hazardstudio.tech/health -> {"status":"ok"}
- https://hazardstudio.tech/ -> главная страница
- отправьте /start боту в Telegram.

Примечание:
- База SQLite и загруженные файлы находятся в контейнере (/app/hazardstudio.sqlite3
  и /app/uploads). Включите постоянный диск/volume в Bothost, если доступно,
  иначе данные могут пропасть при пересборке или переносе контейнера.
