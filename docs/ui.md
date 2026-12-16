# The web interface

The interface estimators use lives in `web/`: TypeScript, [Preact](https://preactjs.com) with signals, built by [Vite](https://vite.dev). The build is committed in `src/zeal/web/static/app/`, so installing and running Zeal never needs Node. CI rebuilds it and fails if the committed files differ from the source.

The interface is served at `/`. The previous page stays at `/classic/` for one release, for the Labs tabs, and is reached from the account menu when Labs is on; old `/next/` links lead to `/`. A new tender starts from its CCTP alone or from its whole folder: dropped (folders are walked in the browser), picked with "From a folder", or as a `.zip`; each file is sent with its path in the folder. If the server finds several CCTPs and none names the joinery lot, the upload row offers them as buttons. In the tender, the Documents panel shows the CCTP and DPGF, then the rest of the folder grouped by kind, each file a download. Administrators manage people (`#/people`, from the account menu) and delete tenders from the list.

## Working on it

```bash
cd web
npm ci
npm run dev      # http://localhost:5173/, the API proxied to a server on :8000
npm run build    # types, then the build into src/zeal/web/static/app
npm test         # unit tests (Vitest)
npm run e2e      # browser and accessibility tests (Playwright, axe-core): starts its own server
```

Commit the rebuilt files with the source change.

## Rules the code keeps

- **Colours, type and spacing come from `src/styles/tokens.css` only.** `src/lib/tokens.test.ts` checks every text colour against every ground for WCAG AA contrast.
- **One signal colour.** `--check` (site orange) means "a person must look at this", and nothing else. Every state is a mark and a word, never colour alone.
- **Every word on screen goes through the catalogue.** Write it in English inside `t("…")` or `count(n, "…", "…")`, or `say("…")` when it is stored and shown later, and add its French to `_UI` in `src/zeal/i18n/fr.py`. `tests/test_i18n.py` fails on a text with no French.
- **Nothing is fetched from another host.** Fonts (IBM Plex, SIL OFL 1.1) and icons (Lucide, ISC) are bundled; their licences ship in `licences/`. The page runs under the server's content security policy: no inline script or style attribute in the HTML.
- **Keyboard first.** Every action works without a mouse; menus follow the WAI-ARIA menu button pattern; focus is always visible.
- `#/kit` shows the components and tokens on one page, for review.
