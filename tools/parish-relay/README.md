# Parish mode relay

A Cloudflare Worker that passes one phone's place in the service (the parish's **leader**) to every
phone **following** that parish. Followers' phones don't listen or send anything; only the leader's
place (service, sentence, word, and the chant progress) goes through here, never audio.

Each parish has a lasting **code** (6 letters/digits, e.g. `K7QM4P`) that followers type once, and a
**leader key** for the phone(s) that lead. One Durable Object per parish, with hibernating
WebSockets, so a parish costs next to nothing between services.

## Try it on your Mac (no Cloudflare account needed)

```sh
cd tools/parish-relay
wrangler dev --ip 0.0.0.0 --port 8787
```

In a Debug build: Settings › Developer › Parish server: `http://<your-mac>.local:8787`, then
Settings › Parish › Make a test parish. Another phone (or the simulator) uses the same server and
follows with the code.

## Put it online

```sh
cd tools/parish-relay
wrangler deploy                      # prints https://lalia-parish.<you>.workers.dev
wrangler secret put CREATE_KEY       # optional: only you can make parishes (a long random string)
```

Set `LALIA_PARISH_URL = https:/$()/lalia-parish.<you>.workers.dev` in `Config/Secrets.xcconfig`.
With `CREATE_KEY` set, make a parish with:

```sh
curl -X POST https://lalia-parish.<you>.workers.dev/parish -H "X-Create-Key: $CREATE_KEY" \
     -H "content-type: application/json" -d '{"name": "St Nicholas, Springfield"}'
# → {"code":"K7QM4P","key":"…"}     the code for the parish, the key for its leaders
```

## API

- `POST /parish` `{"name"}` → `{"code","key"}`.
- `GET /parish/CODE` → `{"name","latest"}`, where `latest` is the last place sent.
- `GET /parish/CODE/ws` (WebSocket): follow. You get the latest place straight away, then each one
  as the leader sends it. To lead, add the headers `X-Parish-Role: lead` and `X-Parish-Key: <key>`;
  send places, and you receive `{"type":"count","followers":N}`.
- A place is the app's `ParishSnapshot`:
  `{"v":1,"service":"chrysostom","date":"2026-12-06","line":"chrysostom.cherubic-hymn.b0.s0","word":3,"unsure":0,"hint":null,"chant":null}`.

## Costs and subscriptions

Workers' free plan covers testing. For real parishes, Workers Paid ($5/month) includes plenty of
requests and Durable Object time for many parishes. A leader sends about one small message a
second, and the room sleeps between messages.

To charge parishes, keep `CREATE_KEY` secret and make a parish for each subscriber; to end one,
delete its Durable Object's storage (or add an `active` flag that `fetch` checks).
