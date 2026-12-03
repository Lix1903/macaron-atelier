# Frontend Macaron Atelier

Клиентская часть — приложение на React, TypeScript и Vite для браузера и Telegram Mini App.

## Локальный запуск

Из каталога frontend выполните:

~~~bash
cp .env.example .env.local
npm ci
npm run dev
~~~

По умолчанию Vite обращается к FastAPI на localhost:8000. Для работы с Telegram Mini App нужен корректный initData, переданный Telegram. В обычном браузере предусмотрен демонстрационный режим.

## Проверки

~~~bash
npm run typecheck
npm run test:checkout-outcome
npm run build
~~~

Переменные с префиксом VITE_ попадают в клиентскую сборку. Не помещайте в них пароли, токены и другие секреты.
