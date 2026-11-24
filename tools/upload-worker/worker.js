// Receives testers' recordings from the Lalia app and stores them in an R2 bucket.
//
//   PUT    /<testerID>/<recordingID>/chunk-000.m4a   audio (5-minute AAC chunks)
//   PUT    /<testerID>/<recordingID>/info.json       tags + manifest (sent last = recording complete)
//   DELETE /<testerID>/<recordingID>/                 tester deletes what they sent
//
// Every request needs `Authorization: Bearer <UPLOAD_TOKEN>`. The token ships inside the app,
// so treat it as a speed bump against random traffic, not real security.

const UUID = "[0-9A-Fa-f-]{36}";
const PATH = new RegExp(`^/(${UUID})/(${UUID})/(.*)$`);
const FILE = /^(chunk-\d{3}\.m4a|info\.json)$/;
const MAX_BYTES = 60 * 1024 * 1024;

export default {
  async fetch(req, env) {
    if (!env.UPLOAD_TOKEN) return new Response("not configured", { status: 503 });
    if (req.headers.get("authorization") !== `Bearer ${env.UPLOAD_TOKEN}`) {
      return new Response("unauthorized", { status: 401 });
    }
    const m = new URL(req.url).pathname.match(PATH);
    if (!m) return new Response("bad path", { status: 400 });
    const prefix = `${m[1]}/${m[2]}/`;
    const name = m[3];

    if (req.method === "PUT") {
      if (!FILE.test(name)) return new Response("bad file name", { status: 400 });
      const size = Number(req.headers.get("content-length") || 0);
      if (!size || size > MAX_BYTES) return new Response("bad size", { status: 413 });
      await env.BUCKET.put(prefix + name, req.body, {
        httpMetadata: { contentType: req.headers.get("content-type") || "application/octet-stream" },
      });
      return new Response(null, { status: 201 });
    }

    if (req.method === "DELETE" && name === "") {
      let cursor;
      do {
        const page = await env.BUCKET.list({ prefix, cursor });
        if (page.objects.length) await env.BUCKET.delete(page.objects.map((o) => o.key));
        cursor = page.truncated ? page.cursor : undefined;
      } while (cursor);
      return new Response(null, { status: 204 });
    }

    return new Response("method not allowed", { status: 405 });
  },
};
