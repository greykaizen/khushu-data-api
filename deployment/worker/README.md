# Khushu CDN Cloudflare Worker

Edge SQL read-through cache (KV + optional custom-domain `caches.default`) in front of Turso + `302` redirect to GitHub Releases for large pack downloads.

## First-Time Live Deploy

1. Register a `*.workers.dev` subdomain once in the Cloudflare Dashboard (`Workers & Pages`).
2. Deploy the Worker and upload the 12 read-only Turso secrets from `.dev.vars`:
   ```bash
   npx wrangler deploy
   python3 -c 'import json; d=dict(l.strip().split("=",1) for l in open(".dev.vars") if "=" in l); print(json.dumps(d))' | npx wrangler secret bulk
   ```
3. Set `khushuCdnBaseUrl` and `khushuCdnSqlUrl` in `Khushu-new/local.properties` (and `BuildConfig` defaults if publishing F-Droid builds).
