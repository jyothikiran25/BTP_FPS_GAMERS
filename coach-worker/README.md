# Economy coach backend (Cloudflare Worker)

The coach page on the website (`docs/coach.html`) works out a rule-based diagnosis of a player's economy from the analysis data. This Worker sends that diagnosis to an open-weight model, **gpt-oss-120b** on Cloudflare Workers AI, which writes the tips and answers follow-up questions. If gpt-oss-120b fails, it falls back to Llama 3.3 70B.

The model is called through the Workers AI binding, so there is no API key in this repository or on the website.

## Set up (one click)

Needs Node.js 18+, the GitHub CLI signed in (`gh auth login`) and a free Cloudflare account.

On Windows, double-click `setup.bat` (elsewhere: `node setup.mjs`). It signs in to Cloudflare, deploys the Worker, stores the HenrikDev key as a secret, tests both features and writes the server address to `coach-config.json` on the website. It is safe to run again.

By hand, the same steps are `npx wrangler login`, `npx wrangler deploy`, then putting the printed URL in `docs/coach-config.json`.

### Riot ID lookup (VALORANT)

The page can fetch a player's last 10 competitive matches from their Riot ID through the HenrikDev API. The key is stored as a Worker secret, never in the code:

```
npx wrangler secret put HENRIK_KEY
```

Paste your HenrikDev key when it asks. The Worker sends back only a small per-round summary for that one player (loadout, round result, kills, deaths, plants, defuses), cached for 10 minutes. Buy types are worked out on the page with the same rule as the research data.

Steam ID lookup is not offered: the public CS2 match services (Leetify, FACEIT) only give match totals, not money or buys per round, so they can't support an economy analysis.

Check it: open `<URL>/health` in a browser, it should show `{"ok":true,...,"riot_lookup":true}` once the key is set.

## Limits

- Free Workers AI allowance: 10,000 neurons a day. When it runs out the page still shows the rule-based tips and says the AI part is offline until the next day.
- Each visitor is limited to 10 requests a minute.
- Only requests from `jyothikiran25.github.io` (and localhost for testing) are accepted.

## What the model is told

See `SYSTEM` in `src/index.js`. It may only use numbers from the diagnosis, every tip must point to a measured finding, and uncertain findings must be marked as uncertain.
