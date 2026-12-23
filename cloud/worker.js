// Kimo Cloud: a tiny relay that lives on Cloudflare.
//
// Kimo apps that have no Gemini key of their own send their requests here,
// and this adds YOUR key (stored as a secret on Cloudflare) before passing
// them on to Google. The key never leaves Cloudflare, so nobody can dig it
// out of the app.
//
// Setup: add secrets called GEMINI_API_KEY and (optional) GROQ_API_KEY to this Worker.
// Optional: a rate-limit binding called LIMITER and a Workers AI binding called AI
// (for pictures), see wrangler.toml.

const GOOGLE = "https://generativelanguage.googleapis.com/v1beta";

// Only Gemini Flash text models, so nobody can use your key for expensive stuff
function allowedModel(name) {
  return /^gemini-[\w.-]*flash[\w.-]*$/.test(name) &&
    !/(image|tts|live|audio|embed|computer|robotics)/.test(name);
}

function reply(status, message) {
  return new Response(JSON.stringify({ error: message }), {
    status,
    headers: { "content-type": "application/json" },
  });
}

export default {
  async fetch(request, env) {
    if (request.headers.get("x-kimo") !== "1") return reply(403, "This is Kimo's brain relay.");

    // Don't let one person use up everyone's free limit
    if (env.LIMITER) {
      const who = request.headers.get("cf-connecting-ip") || "unknown";
      const { success } = await env.LIMITER.limit({ key: who });
      if (!success) return reply(429, "Slow down a bit, then try again.");
    }

    const url = new URL(request.url);

    // AI pictures, made free on Cloudflare (Workers AI): POST /image {"prompt": "..."}
    if (url.pathname === "/image") {
      if (!env.AI) return reply(500, "The relay has no AI binding yet.");
      if (request.method !== "POST") return reply(404, "Not found.");
      const { prompt } = await request.json().catch(() => ({}));
      if (!prompt || typeof prompt !== "string") return reply(400, "Say what to draw.");
      const out = await env.AI.run("@cf/black-forest-labs/flux-1-schnell", {
        prompt: prompt.slice(0, 1500),
        steps: 6,
      });
      return new Response(JSON.stringify({ image: out.image }), {
        headers: { "content-type": "application/json" },
      });
    }

    // Groq (super fast, runs Meta's Llama and Whisper): /groq/openai/v1/...
    if (url.pathname.startsWith("/groq/")) {
      if (!env.GROQ_API_KEY) return reply(500, "The relay has no GROQ_API_KEY secret yet.");
      const path = url.pathname.slice("/groq".length);
      const allowed = ["/openai/v1/models", "/openai/v1/chat/completions", "/openai/v1/audio/transcriptions"];
      if (!allowed.includes(path)) return reply(404, "Not found.");
      const body = request.method === "POST" ? await request.arrayBuffer() : undefined;
      if (body && body.byteLength > 5_000_000) return reply(413, "That's too big.");
      return fetch(`https://api.groq.com${path}`, {
        method: request.method,
        headers: {
          authorization: `Bearer ${env.GROQ_API_KEY}`,
          ...(request.headers.get("content-type") ? { "content-type": request.headers.get("content-type") } : {}),
        },
        body,
      });
    }

    if (!env.GEMINI_API_KEY) return reply(500, "The relay has no GEMINI_API_KEY secret yet.");
    const key = { "x-goog-api-key": env.GEMINI_API_KEY };

    // List the models (Kimo uses this to pick the fastest one)
    if (request.method === "GET" && url.pathname === "/v1beta/models") {
      const listed = await fetch(`${GOOGLE}/models?pageSize=500`, { headers: key });
      const data = await listed.json();
      data.models = (data.models || []).filter((m) => allowedModel(m.name.replace("models/", "")));
      return new Response(JSON.stringify(data), { headers: { "content-type": "application/json" } });
    }

    // Ask a model
    const match = url.pathname.match(/^\/v1beta\/models\/([^/:]+):generateContent$/);
    if (request.method !== "POST" || !match) return reply(404, "Not found.");
    if (!allowedModel(match[1])) return reply(403, "That model isn't allowed here.");

    const body = await request.text();
    if (body.length > 3_000_000) return reply(413, "That's too big.");

    return fetch(`${GOOGLE}/models/${match[1]}:generateContent`, {
      method: "POST",
      headers: { "content-type": "application/json", ...key },
      body,
    });
  },
};
