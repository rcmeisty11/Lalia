# Upload server for tester recordings

A Cloudflare Worker that stores what testers send from the Record tab in an R2 bucket.
R2's free tier (10 GB of storage) holds a few hundred full services.

## One-time setup

```sh
npm install -g wrangler
wrangler login
wrangler r2 bucket create lalia-recordings
cd tools/upload-worker
wrangler secret put UPLOAD_TOKEN      # paste a long random string, e.g. from `uuidgen`
wrangler deploy                       # prints https://lalia-upload.<you>.workers.dev
```

Then copy `Config/Secrets.example.xcconfig` to `Config/Secrets.xcconfig` (git ignores it, so the
token stays off GitHub) and set:

```
LALIA_UPLOAD_URL = https:/$()/lalia-upload.<you>.workers.dev
LALIA_UPLOAD_TOKEN = <the same token>
```

(`//` starts a comment in .xcconfig files, hence `/$()/`.) Archive, and upload to TestFlight. Without these two settings the app
still works: testers use **Export as File…** and AirDrop or email you the .zip.

## Getting the data out

```sh
# rclone, with an R2 remote configured (R2 › Manage API tokens)
rclone sync r2:lalia-recordings ~/Lalia/LaliaData/submissions
```

Each recording is a folder `<testerID>/<recordingID>/` with `chunk-NNN.m4a` files and
`info.json`. Only use a folder once `info.json` is there (it is sent last). `info.json` has:

- `chunks`: file names and lengths in seconds. Join them in order for the full recording.
- `parts`: what the tester tagged, in order. `kind` is `section` (with `service`, `section`, the
  Greek `text` of the part), `unknown`, or `other` (with `note`). `t` is the second where it began
  if they tagged it while recording; if `t` is missing, only the order is known.
- `created`, `duration`, `note`, `parish`, `device`, `app`.
- Schema 2 adds `service` (what the tester picked, or null for "Not sure"), `source` (`app` or
  `file`) and `original` (the file name, for an added file). `parts` is usually empty now:
  `tools/fetch_uploads.py` and `tools/tag_service.py` work the parts out on the Mac.
