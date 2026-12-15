# VillageCycle

A platform for village savings groups in Zambia: members' savings, loans, end-of-cycle share-out, group chat
and notifications. VillageCycle records money that moves by mobile money, bank or cash. It never holds or
moves funds.

| Folder | What it is |
|---|---|
| [`backend/`](backend/README.md) | Django + Django REST Framework API, WebSockets (Channels), PostgreSQL in production |
| [`frontend/`](frontend/README.md) | React + TypeScript progressive web app (Vite) |

To run both locally: start the backend (`backend/README.md`), optionally run `python manage.py seed_demo` for
sample data, then `npm install` and `npm run dev` in `frontend/`, and open http://localhost:5173.
