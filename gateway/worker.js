/**
 * VerbaTrail Managed AI Gateway (Cloudflare Worker)
 * Keeps the upstream LLM API key strictly server-side and enforces per-device & per-IP daily quotas.
 */

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const MAX_TOKENS_CAP = 1024;

function jsonResponse(body, status = 200, extraHeaders = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      ...extraHeaders,
    },
  });
}

function utcDayKey() {
  return new Date().toISOString().slice(0, 10);
}

async function checkAndIncrementQuota(kv, key, limit) {
  if (!kv || limit <= 0) return { allowed: true, used: 0, remaining: limit };
  const current = Number((await kv.get(key)) || "0");
  if (current >= limit) {
    return { allowed: false, used: current, remaining: 0 };
  }
  const next = current + 1;
  await kv.put(key, String(next), { expirationTtl: 60 * 60 * 36 });
  return { allowed: true, used: next, remaining: Math.max(0, limit - next) };
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method === "GET" && url.pathname === "/health") {
      return jsonResponse({ ok: true, service: "verbatrail-gateway" });
    }
    if (request.method !== "POST" || url.pathname !== "/v1/chat/completions") {
      return jsonResponse({ error: { code: "NOT_FOUND", message: "Unsupported endpoint." } }, 404);
    }

    const installId = (request.headers.get("X-VerbaTrail-Install-Id") || "").trim();
    if (!UUID_RE.test(installId)) {
      return jsonResponse(
        { error: { code: "INVALID_INSTALL_ID", message: "Missing or invalid X-VerbaTrail-Install-Id." } },
        400
      );
    }

    if (!env.UPSTREAM_API_KEY) {
      return jsonResponse(
        { error: { code: "GATEWAY_MISCONFIGURED", message: "Upstream API key is not configured." } },
        503
      );
    }

    let payload;
    try {
      payload = await request.json();
    } catch {
      return jsonResponse({ error: { code: "INVALID_JSON", message: "Request body must be valid JSON." } }, 400);
    }

    const allowedModels = (env.ALLOWED_MODELS || "deepseek-chat")
      .split(",")
      .map((item) => item.trim())
      .filter(Boolean);
    const requestedModel = typeof payload.model === "string" ? payload.model.trim() : allowedModels[0];
    if (!allowedModels.includes(requestedModel)) {
      return jsonResponse(
        { error: { code: "MODEL_NOT_ALLOWED", message: `Model '${requestedModel}' is not allowed.` } },
        403
      );
    }

    const day = utcDayKey();
    const deviceLimit = Number(env.DAILY_DEVICE_LIMIT || "10");
    const ipLimit = Number(env.DAILY_IP_LIMIT || "30");
    const clientIp = request.headers.get("CF-Connecting-IP") || "unknown";

    const deviceQuota = await checkAndIncrementQuota(env.QUOTA_KV, `dev:${day}:${installId}`, deviceLimit);
    if (!deviceQuota.allowed) {
      return jsonResponse(
        { error: { code: "QUOTA_EXCEEDED", message: "今日免费 AI 额度已用完，请明天再试或切换本地规则/自定义密钥。" } },
        429,
        { "X-RateLimit-Remaining": "0" }
      );
    }
    const ipQuota = await checkAndIncrementQuota(env.QUOTA_KV, `ip:${day}:${clientIp}`, ipLimit);
    if (!ipQuota.allowed) {
      return jsonResponse(
        { error: { code: "IP_RATE_LIMITED", message: "当前网络请求过于频繁，请稍后再试。" } },
        429,
        { "X-RateLimit-Remaining": "0" }
      );
    }

    const upstreamBase = (env.UPSTREAM_BASE_URL || "https://api.deepseek.com/v1").replace(/\/+$/, "");
    const sanitizedPayload = {
      ...payload,
      model: requestedModel,
      stream: false,
      max_tokens: Math.min(Number(payload.max_tokens || MAX_TOKENS_CAP), MAX_TOKENS_CAP),
    };

    const upstreamResponse = await fetch(`${upstreamBase}/chat/completions`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${env.UPSTREAM_API_KEY}`,
      },
      body: JSON.stringify(sanitizedPayload),
    });

    const responseText = await upstreamResponse.text();
    return new Response(responseText, {
      status: upstreamResponse.status,
      headers: {
        "Content-Type": "application/json; charset=utf-8",
        "X-RateLimit-Remaining": String(deviceQuota.remaining),
      },
    });
  },
};
