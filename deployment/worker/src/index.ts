export interface Env {
  KHUSHU_SQL_CACHE: KVNamespace;
  PACKS_MANIFEST_URL: string;
  PACK_URL_TEMPLATE: string;
  MIDAD_PACK_BASE_URL: string;
  SQL_CACHE_TTL_SECONDS: string;
  MANIFEST_CACHE_TTL_SECONDS: string;
  TURSO_URL_QURAN?: string;
  TURSO_TOKEN_QURAN?: string;
  TURSO_URL_TAFSIR?: string;
  TURSO_TOKEN_TAFSIR?: string;
  TURSO_URL_WBW?: string;
  TURSO_TOKEN_WBW?: string;
  TURSO_URL_HADITH?: string;
  TURSO_TOKEN_HADITH?: string;
  TURSO_URL_CONTENT?: string;
  TURSO_TOKEN_CONTENT?: string;
  TURSO_URL_AUDIO?: string;
  TURSO_TOKEN_AUDIO?: string;
}

type FamilyKey = "quran" | "tafsir" | "wbw" | "hadith" | "content" | "audio";

const FAMILY_TO_ENV: Record<FamilyKey, { urlKey: keyof Env; tokenKey: keyof Env }> = {
  quran: { urlKey: "TURSO_URL_QURAN", tokenKey: "TURSO_TOKEN_QURAN" },
  tafsir: { urlKey: "TURSO_URL_TAFSIR", tokenKey: "TURSO_TOKEN_TAFSIR" },
  wbw: { urlKey: "TURSO_URL_WBW", tokenKey: "TURSO_TOKEN_WBW" },
  hadith: { urlKey: "TURSO_URL_HADITH", tokenKey: "TURSO_TOKEN_HADITH" },
  content: { urlKey: "TURSO_URL_CONTENT", tokenKey: "TURSO_TOKEN_CONTENT" },
  audio: { urlKey: "TURSO_URL_AUDIO", tokenKey: "TURSO_TOKEN_AUDIO" },
};

const FORBIDDEN_SQL_KEYWORD =
  /\b(INSERT|UPDATE|DELETE|REPLACE|DROP|ALTER|CREATE|ATTACH|DETACH|PRAGMA|VACUUM|REINDEX|BEGIN|COMMIT|ROLLBACK|SAVEPOINT|RELEASE)\b/i;

const SAFE_SEGMENT = /^[a-zA-Z0-9._-]+$/;

/**
 * Strips SQL comments and string/quoted literals before running defense-in-depth
 * keyword/semicolon checks so text inside search string literals is never rejected.
 */
function stripSqlLiteralsAndComments(sql: string): string {
  let out = "";
  let i = 0;
  const n = sql.length;
  while (i < n) {
    const ch = sql[i];
    const next = i + 1 < n ? sql[i + 1] : "";
    // -- line comment
    if (ch === "-" && next === "-") {
      i += 2;
      while (i < n && sql[i] !== "\n") i++;
      out += " ";
      continue;
    }
    // /* block comment */
    if (ch === "/" && next === "*") {
      i += 2;
      while (i < n && !(sql[i] === "*" && sql[i + 1] === "/")) i++;
      i += 2;
      out += " ";
      continue;
    }
    // '...' or "..." literals
    if (ch === "'" || ch === '"') {
      const quote = ch;
      i++;
      while (i < n) {
        if (sql[i] === quote) {
          if (i + 1 < n && sql[i + 1] === quote) {
            i += 2;
            continue;
          }
          i++;
          break;
        }
        i++;
      }
      out += " '' ";
      continue;
    }
    out += ch;
    i++;
  }
  return out;
}

function isReadOnlySql(rawSql: string): boolean {
  const cleaned = stripSqlLiteralsAndComments(rawSql).trim();
  if (!cleaned) return false;
  // Block multi-statement semicolons (allow optional trailing semicolon only after trimming).
  const withoutTrailingSemi = cleaned.endsWith(";") ? cleaned.slice(0, -1).trim() : cleaned;
  if (withoutTrailingSemi.includes(";")) return false;
  if (!/^(SELECT|WITH)\b/i.test(withoutTrailingSemi)) return false;
  if (FORBIDDEN_SQL_KEYWORD.test(withoutTrailingSemi)) return false;
  return true;
}

interface TursoPipelineInspection {
  valid: boolean;
  readOnly: boolean;
  hasBaton: boolean;
}

function inspectTursoRequest(bodyText: string): TursoPipelineInspection {
  try {
    const parsed = JSON.parse(bodyText) as {
      baton?: unknown;
      requests?: Array<{
        type?: unknown;
        stmt?: { sql?: unknown };
        batch?: { steps?: Array<{ stmt?: { sql?: unknown } }> };
      }>;
    };
    const hasBaton = parsed.baton !== undefined && parsed.baton !== null && parsed.baton !== "";
    if (!Array.isArray(parsed.requests) || parsed.requests.length === 0) {
      return { valid: false, readOnly: false, hasBaton };
    }
    for (const req of parsed.requests) {
      if (req.type === "execute" && typeof req.stmt?.sql === "string") {
        if (!isReadOnlySql(req.stmt.sql)) return { valid: true, readOnly: false, hasBaton };
      } else if (req.type === "batch" && Array.isArray(req.batch?.steps)) {
        for (const step of req.batch.steps) {
          if (typeof step.stmt?.sql !== "string" || !isReadOnlySql(step.stmt.sql)) {
            return { valid: true, readOnly: false, hasBaton };
          }
        }
      } else if (req.type !== "close") {
        return { valid: true, readOnly: false, hasBaton };
      }
    }
    return { valid: true, readOnly: true, hasBaton };
  } catch {
    return { valid: false, readOnly: false, hasBaton: false };
  }
}

function isCacheableTursoSuccess(responseText: string): boolean {
  try {
    const root = JSON.parse(responseText) as {
      error?: unknown;
      results?: Array<{
        type?: unknown;
        error?: unknown;
        response?: {
          result?: {
            step_errors?: Array<unknown>;
          };
        };
      }>;
    };
    if (root.error !== undefined && root.error !== null) return false;
    if (!Array.isArray(root.results) || root.results.length === 0) return false;
    for (const r of root.results) {
      if (r.type !== "ok" || (r.error !== undefined && r.error !== null)) return false;
      const stepErrors = r.response?.result?.step_errors;
      if (Array.isArray(stepErrors) && stepErrors.some((e) => e !== null && e !== undefined)) {
        return false;
      }
    }
    return true;
  } catch {
    return false;
  }
}

async function sha256Hex(input: string): Promise<string> {
  const bytes = new TextEncoder().encode(input);
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

function jsonResponse(body: string, status: number, extraHeaders: Record<string, string> = {}): Response {
  return new Response(body, {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      ...extraHeaders,
    },
  });
}

async function handleSqlPipeline(
  request: Request,
  family: string,
  env: Env,
  ctx: ExecutionContext,
): Promise<Response> {
  if (!(family in FAMILY_TO_ENV)) {
    return jsonResponse(JSON.stringify({ error: `Unknown database family: ${family}` }), 404);
  }

  const bodyText = await request.text();
  const inspection = inspectTursoRequest(bodyText);
  if (!inspection.valid) {
    return jsonResponse(JSON.stringify({ error: "Invalid Turso pipeline payload" }), 400);
  }
  if (!inspection.readOnly) {
    return jsonResponse(JSON.stringify({ error: "Only read-only SELECT/WITH queries are permitted" }), 403);
  }

  const mapping = FAMILY_TO_ENV[family as FamilyKey];
  const rawUrl = env[mapping.urlKey] as string | undefined;
  const token = env[mapping.tokenKey] as string | undefined;
  if (!rawUrl || !token) {
    return jsonResponse(JSON.stringify({ error: `Turso backend not configured for ${family}` }), 503);
  }

  const sqlTtl = Math.max(604800, Number.parseInt(env.SQL_CACHE_TTL_SECONDS || "2592000", 10) || 2592000);
  const tursoBase = rawUrl.replace(/^libsql:\/\//i, "https://").replace(/\/+$/, "");

  if (inspection.hasBaton) {
    const upstream = await fetch(`${tursoBase}/v2/pipeline`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        "Content-Type": "application/json",
      },
      body: bodyText,
    });
    const text = await upstream.text();
    return jsonResponse(text, upstream.status, { "X-Cache": "BYPASS-BATON" });
  }

  const digest = await sha256Hex(`${family}:${bodyText}`);
  const kvKey = `sql:${family}:v1:${digest}`;
  const edgeCacheUrl = new URL(`https://cache.khushu.internal/sql/${family}/v1/${digest}`);
  const edgeCacheKey = new Request(edgeCacheUrl.toString(), { method: "GET" });

  // 1) Custom-domain edge Cache API check (fast path when attached to a custom zone)
  const edgeCache = (caches as unknown as { default?: Cache }).default;
  if (edgeCache) {
    const edgeHit = await edgeCache.match(edgeCacheKey);
    if (edgeHit) {
      const hitHeaders = new Headers(edgeHit.headers);
      hitHeaders.set("X-Cache", "HIT-EDGE");
      return new Response(edgeHit.body, { status: edgeHit.status, headers: hitHeaders });
    }
  }

  // 2) KV read-through cache (works reliably on *.workers.dev)
  const kvHit = await env.KHUSHU_SQL_CACHE.get(kvKey, "text");
  if (kvHit !== null) {
    return jsonResponse(kvHit, 200, {
      "X-Cache": "HIT-KV",
      "Cache-Control": `public, max-age=${sqlTtl}`,
    });
  }

  // 3) Upstream Turso query (read-only token)
  const upstream = await fetch(`${tursoBase}/v2/pipeline`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
    },
    body: bodyText,
  });
  const responseText = await upstream.text();

  if (!upstream.ok || !isCacheableTursoSuccess(responseText)) {
    return jsonResponse(responseText, upstream.status, {
      "X-Cache": "BYPASS-ERROR",
      "Cache-Control": "no-store",
    });
  }

  const cachedResponse = jsonResponse(responseText, 200, {
    "X-Cache": "MISS",
    "Cache-Control": `public, max-age=${sqlTtl}`,
  });

  if (edgeCache) {
    ctx.waitUntil(edgeCache.put(edgeCacheKey, cachedResponse.clone()).catch(() => {}));
  }
  ctx.waitUntil(
    env.KHUSHU_SQL_CACHE.put(kvKey, responseText, { expirationTtl: sqlTtl }).catch(() => {}),
  );

  return cachedResponse;
}

async function handleManifest(env: Env, ctx: ExecutionContext): Promise<Response> {
  const manifestTtl = Math.max(60, Number.parseInt(env.MANIFEST_CACHE_TTL_SECONDS || "300", 10) || 300);
  const kvKey = "manifest:packs.json:v1";
  const edgeCache = (caches as unknown as { default?: Cache }).default;
  const edgeCacheKey = new Request("https://cache.khushu.internal/manifest/packs.json/v1", { method: "GET" });

  if (edgeCache) {
    const edgeHit = await edgeCache.match(edgeCacheKey);
    if (edgeHit) {
      const headers = new Headers(edgeHit.headers);
      headers.set("X-Cache", "HIT-EDGE");
      return new Response(edgeHit.body, { status: edgeHit.status, headers });
    }
  }

  const kvHit = await env.KHUSHU_SQL_CACHE.get(kvKey, "text");
  if (kvHit !== null) {
    return jsonResponse(kvHit, 200, {
      "X-Cache": "HIT-KV",
      "Cache-Control": `public, max-age=${manifestTtl}`,
    });
  }

  const upstream = await fetch(env.PACKS_MANIFEST_URL, { method: "GET" });
  const text = await upstream.text();
  if (!upstream.ok) {
    return jsonResponse(text || JSON.stringify({ error: "Manifest fetch failed" }), upstream.status, {
      "X-Cache": "BYPASS-ERROR",
      "Cache-Control": "no-store",
    });
  }

  try {
    const parsed = JSON.parse(text) as { packs?: unknown };
    if (!Array.isArray(parsed.packs)) {
      throw new Error("Invalid manifest");
    }
  } catch {
    return jsonResponse(JSON.stringify({ error: "Invalid manifest payload" }), 502, {
      "X-Cache": "BYPASS-ERROR",
      "Cache-Control": "no-store",
    });
  }

  const resp = jsonResponse(text, 200, {
    "X-Cache": "MISS",
    "Cache-Control": `public, max-age=${manifestTtl}`,
  });

  if (edgeCache) {
    ctx.waitUntil(edgeCache.put(edgeCacheKey, resp.clone()).catch(() => {}));
  }
  ctx.waitUntil(
    env.KHUSHU_SQL_CACHE.put(kvKey, text, { expirationTtl: manifestTtl }).catch(() => {}),
  );
  return resp;
}

export default {
  async fetch(request: Request, env: Env, ctx: ExecutionContext): Promise<Response> {
    const url = new URL(request.url);
    const path = url.pathname;

    if (request.method === "GET" && path === "/health") {
      return jsonResponse(JSON.stringify({ ok: true, service: "khushu-cdn" }), 200);
    }

    // POST /sql/:family/v2/pipeline
    const sqlMatch = path.match(/^\/sql\/([a-z]+)\/v2\/pipeline$/);
    if (request.method === "POST" && sqlMatch) {
      return handleSqlPipeline(request, sqlMatch[1], env, ctx);
    }

    // GET /manifest/packs.json
    if (request.method === "GET" && path === "/manifest/packs.json") {
      return handleManifest(env, ctx);
    }

    // GET /packs/:family/:version/:file -> 302 redirect directly to GitHub Releases (Fastly CDN)
    const packMatch = path.match(/^\/packs\/([^/]+)\/([^/]+)\/([^/]+)$/);
    if (request.method === "GET" && packMatch) {
      const [, family, version, file] = packMatch;
      if (!SAFE_SEGMENT.test(family) || !SAFE_SEGMENT.test(version) || !SAFE_SEGMENT.test(file)) {
        return jsonResponse(JSON.stringify({ error: "Invalid pack path segment" }), 400);
      }
      const target = env.PACK_URL_TEMPLATE
        .replace("{family}", family)
        .replace("{version}", version)
        .replace("{rev}", version)
        .replace("{file}", file);
      return new Response(null, {
        status: 302,
        headers: {
          Location: target,
          "Cache-Control": "public, max-age=300",
        },
      });
    }

    // GET /midad/* -> 302 redirect directly to raw.githubusercontent.com / GH release CDN
    if (request.method === "GET" && path.startsWith("/midad/")) {
      const rel = path.slice("/midad/".length).replace(/^\/+/, "");
      if (!rel || rel.includes("..")) {
        return jsonResponse(JSON.stringify({ error: "Invalid midad asset path" }), 400);
      }
      const base = env.MIDAD_PACK_BASE_URL.replace(/\/+$/, "");
      return new Response(null, {
        status: 302,
        headers: {
          Location: `${base}/${rel}`,
          "Cache-Control": "public, max-age=300",
        },
      });
    }

    return jsonResponse(JSON.stringify({ error: "Not found" }), 404);
  },
};
