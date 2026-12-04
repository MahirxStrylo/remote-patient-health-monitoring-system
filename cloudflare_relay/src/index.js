const RENDER_ORIGIN = "https://remote-health-backend-4np8.onrender.com";
const KEEPALIVE_TIMEOUT_MS = 8000;

export default {
  async fetch(request) {
    const incomingUrl = new URL(request.url);
    const targetUrl = new URL(incomingUrl.pathname + incomingUrl.search, RENDER_ORIGIN);

    const headers = new Headers();
    const forwardHeaderNames = ["content-type", "x-device-api-key", "accept"];
    for (const name of forwardHeaderNames) {
      const value = request.headers.get(name);
      if (value !== null) {
        headers.set(name, value);
      }
    }

    const method = request.method.toUpperCase();
    const hasBody = method !== "GET" && method !== "HEAD";

    const upstreamRequest = new Request(targetUrl.toString(), {
      method,
      headers,
      body: hasBody ? request.body : undefined,
      redirect: "manual",
    });

    const upstreamResponse = await fetch(upstreamRequest);
    return new Response(upstreamResponse.body, {
      status: upstreamResponse.status,
      statusText: upstreamResponse.statusText,
      headers: upstreamResponse.headers,
    });
  },

  async scheduled(controller, env, ctx) {
    const abortController = new AbortController();
    const timeoutId = setTimeout(() => abortController.abort(), KEEPALIVE_TIMEOUT_MS);
    try {
      const response = await fetch(`${RENDER_ORIGIN}/health`, {
        method: "GET",
        headers: { accept: "application/json" },
        signal: abortController.signal,
      });
      if (response.body) {
        await response.body.cancel().catch(() => {});
      }
      console.log(`Keep-alive HTTP ${response.status}`);
    } catch (err) {
      console.error(`Keep-alive error: ${err?.name || "Error"}`);
    } finally {
      clearTimeout(timeoutId);
    }
  },
};
