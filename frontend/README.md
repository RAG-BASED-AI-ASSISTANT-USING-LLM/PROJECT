# KTU AI Frontend

Production-oriented React + Vite + TypeScript frontend for the KTU AI academic platform.

## Stack
- React + TypeScript
- Vite
- React Router
- Lucide icons
- CSS variables for Apple-inspired light/dark themes
- API service boundary via `src/services/api.ts`

## Run

```bash
npm install
npm run dev
```

Build:

```bash
npm run build
```

## Backend integration

Set `VITE_API_BASE_URL` in `.env`.

Expected API contract is documented by the calls in `src/services/api.ts`:
- `POST /assistant/chat`
- `GET /subjects/:id`
- `GET /subjects/:id/materials`
- `GET /practice/daily`
- `GET /student/progress`
- `GET /student/achievements`
- `GET /leaderboard?semester=S7`

The UI is intentionally separated from the API layer so real backend services can replace the current development fallback without rewriting page components.

## Main routes

`/` dashboard
`/assistant` RAG assistant
`/subjects` subject list
`/subjects/:id` subject details/materials
`/subjects/:id/unit/:unit` unit learning page
`/pyqs` previous-year questions
`/practice` daily practice/quiz
`/progress` learning analytics
`/achievements` badges and streaks
`/leaderboard` semester leaderboard
`/settings` account/preferences

## Theme

The dashboard supports persistent Light/Dark mode using localStorage. The visual direction follows the supplied references: spacious Apple-like UI, rounded cards, restrained borders, near-black dark mode, clean light mode, blue primary accent, and minimal visual clutter.
