# Open Checklists

## Where it runs (owner, 2026-12-13)
- The website belongs on kitwebhost1 or kitwebhost2. It runs on Cloudflare Pages today; moving it needs the owner's yes.
- Supporting tools belong on kitlab1 or kitlab2, never the website itself.
- The FAA update job runs on kitlab2 (`/opt/openchecklists`, timer `refresh-faa.timer`).
  It publishes `main` from GitHub. Push to GitHub after every production deploy, or the job puts back older pages.
