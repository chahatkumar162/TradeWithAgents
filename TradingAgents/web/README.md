# India F&O Web App

React 19, Vite 8 and TypeScript frontend for the TradingAgents India F&O API.

## Development

Start the API, then run:

```powershell
npm run dev
```

Vite proxies `/api` and WebSocket traffic to `TRADINGAGENTS_API_HOST` and `TRADINGAGENTS_API_PORT`, and adds `TRADINGAGENTS_API_KEY` server-side.

## Demo mode

Open `http://localhost:5173/?demo=1` to review sample layouts. The selection is stored for the browser session. Use `?demo=0` to return to API data.

## Screens

- `/`: overview
- `/instruments`: watchlist
- `/instruments/:symbol`: instrument detail
- `/alerts`: stored alerts
- `/scoreboard`: pattern scoreboard
- `/agents`: analysis runs

## Checks

```powershell
npm run lint
npm run build
```



