// Parish mode relay for Lalia (see README.md). One Durable Object per parish code:
// the leader's phone sends its place over a WebSocket; every follower's WebSocket gets it.
// Hibernating WebSockets: a quiet room costs nothing; only messages wake it.

const ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";   // no 0/O, 1/I
const json = (o, status = 200) =>
  new Response(JSON.stringify(o), { status, headers: { "content-type": "application/json" } });

function randomString(n, alphabet) {
  const b = crypto.getRandomValues(new Uint8Array(n));
  return [...b].map((x) => alphabet[x % alphabet.length]).join("");
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    const parts = url.pathname.split("/").filter(Boolean);
    if (parts[0] !== "parish") return json({ error: "not found" }, 404);

    // POST /parish {"name": "St Nicholas"} → {code, key}. With CREATE_KEY set (wrangler secret put
    // CREATE_KEY), only requests carrying it in X-Create-Key may make parishes.
    if (parts.length === 1 && req.method === "POST") {
      if (env.CREATE_KEY && req.headers.get("X-Create-Key") !== env.CREATE_KEY) return json({ error: "not allowed" }, 403);
      const body = await req.json().catch(() => ({}));
      for (let tries = 0; tries < 5; tries++) {
        const code = randomString(6, ALPHABET);
        const room = env.ROOMS.get(env.ROOMS.idFromName(code));
        const r = await room.fetch("https://room/create", {
          method: "POST",
          body: JSON.stringify({ code, name: String(body.name || "").slice(0, 80) }),
        });
        if (r.status === 200) return r;
      }
      return json({ error: "try again" }, 503);
    }

    // /parish/CODE (GET: the latest place) and /parish/CODE/ws (follow or lead)
    const code = (parts[1] || "").toUpperCase().replace(/[^A-Z0-9]/g, "");
    if (code.length < 4) return json({ error: "bad code" }, 400);
    const room = env.ROOMS.get(env.ROOMS.idFromName(code));
    return room.fetch(req);
  },
};

export class Room {
  constructor(state, env) {
    this.state = state;
    this.latest = null;
    this.savedAt = 0;
  }

  async fetch(req) {
    const url = new URL(req.url);
    if (url.pathname === "/create") {
      if (await this.state.storage.get("key")) return json({ error: "taken" }, 409);
      const { code, name } = await req.json();
      const key = randomString(24, ALPHABET);
      await this.state.storage.put({ key, code, name, created: Date.now() });
      return json({ code, key });
    }
    const key = await this.state.storage.get("key");
    if (!key) return json({ error: "no parish with that code" }, 404);

    if (!url.pathname.endsWith("/ws")) {
      return json({ name: await this.state.storage.get("name"), latest: await this.place() });
    }
    if (req.headers.get("Upgrade") !== "websocket") return json({ error: "websocket expected" }, 426);
    const lead = req.headers.get("X-Parish-Role") === "lead";
    const pair = new WebSocketPair();
    if (lead && req.headers.get("X-Parish-Key") !== key) {
      // accept, say why, close: the app shows the message
      pair[1].accept();
      pair[1].send(JSON.stringify({ type: "error", message: "That leader key doesn’t match this parish." }));
      pair[1].close(4003, "bad key");
      return new Response(null, { status: 101, webSocket: pair[0] });
    }
    this.state.acceptWebSocket(pair[1], [lead ? "lead" : "follow"]);
    if (!lead) {
      const p = await this.place();
      if (p) pair[1].send(p);
    }
    this.counts();
    return new Response(null, { status: 101, webSocket: pair[0] });
  }

  async place() {
    if (this.latest == null) this.latest = (await this.state.storage.get("latest")) || null;
    return this.latest;
  }

  async webSocketMessage(ws, msg) {
    if (!this.state.getTags(ws).includes("lead") || typeof msg !== "string" || msg.length > 4096) return;
    this.latest = msg;
    for (const f of this.state.getWebSockets("follow")) {
      try { f.send(msg); } catch (e) {}
    }
    const now = Date.now();
    if (now - this.savedAt > 10000) {            // kept for late joiners after the room sleeps
      this.savedAt = now;
      await this.state.storage.put("latest", msg);
    }
  }

  async webSocketClose(ws) { this.counts(ws); }
  async webSocketError(ws) { this.counts(ws); }

  counts(gone) {
    const followers = this.state.getWebSockets("follow").filter((w) => w !== gone).length;
    for (const l of this.state.getWebSockets("lead")) {
      try { l.send(JSON.stringify({ type: "count", followers })); } catch (e) {}
    }
  }
}
