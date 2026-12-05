# Deploy DeepFind as a public website

DeepFind is a long-running Python process with an in-memory job queue and a
SQLite database. That means a static host (Netlify, Vercel, GitHub Pages)
cannot run it. You need a host that keeps a container or process alive and,
for accounts to survive restarts, a persistent disk.

Pick one path:

| Path | Cost | Accounts survive restarts? | Effort |
| --- | --- | --- | --- |
| **Render + persistent disk** (recommended) | ~$7/month | Yes | Low |
| **Google Compute Engine VM** | Free-tier eligible, otherwise ~$7–10/month | Yes | Medium (Linux + `gcloud`) |
| **Fly.io + volume** | ~$2–5/month | Yes | Medium (CLI) |
| **Render free** | Free | No — resets on sleep/redeploy | Low |
| **Cloudflare Tunnel from your PC** | Free | Yes while the PC is on | Low, but PC must stay on |

A "real" public website with accounts should use a persistent disk. Free
hosts with ephemeral storage will erase every account whenever the service
restarts.

---

## Option A — Render with a persistent disk (recommended)

### 1. Put the project on GitHub

The easiest route on Windows is [GitHub Desktop](https://desktop.github.com/):

1. Install GitHub Desktop and sign in / create a free GitHub account.
2. **File → Add local repository**, choose `C:\Users\ivand\DeepFind`.
3. When it offers to create a repository, accept. Keep the default branch.
4. Write a summary like `DeepFind public website`, click **Commit to main**,
   then **Publish repository**. Uncheck "Keep this code private" if you want
   the simplest setup (the code is not secret; never commit `.env` or a
   database file).

The included `.gitignore` keeps `.venv`, logs, and `*.db` out of the repo.

### 2. Create the Render service

1. Sign up at <https://render.com> (GitHub login works).
2. Click **New → Blueprint** (or **New → Web Service**).
3. Connect the repository you just published.
4. Render reads `render.yaml` and proposes a **Starter** web service with a
   1 GB disk mounted at `/var/data`.
5. Approve it and deploy. First build takes a few minutes.

If you create the service manually instead, use:

- **Runtime:** Docker
- **Health check path:** `/api/health`
- **Disk:** name `deepfind-data`, mount path `/var/data`, 1 GB
- **Environment variables:**
  - `DEEPFIND_DB=/var/data/deepfind.db`
  - `DEEPFIND_TRUST_PROXY=1`
  - `DEEPFIND_COOKIE_SECURE=1`
  - `DEEPFIND_SECRET=<paste a long random string>`

Generate a secret locally with:

```powershell
[Convert]::ToHexString((1..32 | ForEach-Object { Get-Random -Maximum 256 }))
```

### 3. Open the site

Render gives you a URL like `https://deepfind-xxxx.onrender.com`. Open it,
create an account, and search. Share that URL — anyone in the world can sign
up.

### 4. Add your own domain (optional)

1. Buy a domain (Cloudflare Registrar, Namecheap, Porkbun, …).
2. In Render: **Settings → Custom Domains → Add Custom Domain**.
3. Create the DNS record Render shows (usually a `CNAME` to
   `your-service.onrender.com`).
4. Wait for the certificate. HTTPS is automatic.

### Notes

- **One instance only.** Do not scale the service above one instance. Search
  jobs and rate-limit counters live in process memory; a second instance
  would make polling miss jobs and split limits.
- **Backups.** SQLite is a single file at `/var/data/deepfind.db`. Render's
  disk snapshots or a periodic download are enough for a small site.
- **Updates.** Push to GitHub; Render redeploys. Accounts stay because the
  disk persists.
- **Sleep.** Starter services stay awake. If you downgrade to free, expect
  cold starts.

---

## Option B — Render free (zero cost, accounts reset)

This is fine for a demo, not for a site people rely on.

1. Publish the repo to GitHub as above.
2. **New → Web Service → Docker**.
3. Set the same three environment variables **except** `DEEPFIND_DB`:
   - `DEEPFIND_TRUST_PROXY=1`
   - `DEEPFIND_COOKIE_SECURE=1`
   - `DEEPFIND_SECRET=<random string>`
4. Choose the **Free** plan and deploy.

The free service sleeps after inactivity, cold-starts slowly, and its
filesystem is wiped on every restart or deploy. Accounts and sessions do not
survive.

To get persistence while staying free, see Option D below.

---

## Option C — Fly.io with a volume

Fly runs the same Dockerfile and gives you a persistent volume plus a choice
of region.

1. Install the CLI:

   ```powershell
   iwr https://fly.io/install.ps1 -useb | iex
   ```

2. Sign up and log in:

   ```powershell
   fly auth signup
   fly auth login
   ```

3. Edit `fly.toml` and change `app = "deepfind-change-me"` to a globally
   unique name. Change `primary_region` if you want a different region
   (for example `lhr`, `fra`, `sin`, `syd`).

4. Create the app and volume, set the secret, deploy:

   ```powershell
   cd C:\Users\ivand\DeepFind
   fly launch --no-deploy --copy-config
   fly volumes create deepfind_data --size 1 --region iad
   fly secrets set DEEPFIND_SECRET=YOUR_LONG_RANDOM_VALUE
   fly deploy
   ```

5. Open it:

   ```powershell
   fly open
   ```

6. Custom domain:

   ```powershell
   fly certs add yourdomain.com
   ```

   Then add the DNS records Fly prints.

Keep exactly **one machine**. `fly.toml` already disables auto-stop so
searches are not interrupted mid-run.

---

## Option D — Free, from your own PC (Cloudflare Tunnel)

No hosting bill, and the database stays on your machine. The catch: your PC
must stay on, and the quick-tunnel URL changes each run.

1. Install `cloudflared`:

   ```powershell
   winget install --id Cloudflare.cloudflared
   ```

2. Start DeepFind:

   ```powershell
   cd C:\Users\ivand\DeepFind
   run.bat
   ```

3. In a second terminal:

   ```powershell
   cloudflared tunnel --url http://127.0.0.1:7860
   ```

4. Share the `https://….trycloudflare.com` URL it prints.

For a stable URL and a real domain, create a named Cloudflare Tunnel instead
of a quick tunnel, or use Cloudflare Access to restrict who can join.

Set these before `run.bat` if you want the public URL to work smoothly:

```powershell
$env:DEEPFIND_TRUST_PROXY="1"
$env:DEEPFIND_COOKIE_SECURE="1"
```

---

## Option E — Google Cloud Compute Engine (VM with a persistent disk)

This is the right Google option for the current architecture: a small Linux
VM, Docker, a real disk for SQLite, and Caddy for automatic HTTPS. A single
`e2-micro` in `us-central1`, `us-east1`, or `us-west1` is eligible for Google's
free tier (a billing account is still required).

Do **not** use Google Sites or Google Drive — they cannot run a Python server.
Cloud Run and App Engine are also a poor fit right now: SQLite needs a
persistent disk, and Cloud Run throttles CPU between requests, which would
pause in-flight searches. Using them would mean moving accounts to Cloud SQL
and jobs to Redis.

### 1. Install and configure `gcloud`

Install the [Google Cloud CLI](https://cloud.google.com/sdk/docs/install),
then:

```powershell
gcloud auth login
gcloud config set project YOUR_PROJECT_ID
gcloud services enable compute.googleapis.com
```

### 2. Reserve a static IP and create the VM

```powershell
gcloud compute addresses create deepfind-ip --region=us-central1

gcloud compute instances create deepfind `
  --zone=us-central1-a `
  --machine-type=e2-micro `
  --image-family=ubuntu-2404-lts-amd64 `
  --image-project=ubuntu-os-cloud `
  --boot-disk-size=30GB `
  --boot-disk-type=pd-standard `
  --address=deepfind-ip `
  --tags=deepfind-web
```

Allow web traffic:

```powershell
gcloud compute firewall-rules create deepfind-web `
  --allow=tcp:80,tcp:443 `
  --target-tags=deepfind-web
```

If SSH is not already allowed on the default network:

```powershell
gcloud compute firewall-rules create deepfind-ssh `
  --allow=tcp:22 `
  --target-tags=deepfind-web
```

Find the static IP:

```powershell
gcloud compute addresses describe deepfind-ip --region=us-central1 --format="get(address)"
```

Create an `A` record at your domain registrar pointing your domain to that IP.

### 3. Install Docker on the VM

```powershell
gcloud compute ssh deepfind --zone=us-central1-a
```

Then on the VM:

```bash
sudo apt-get update
sudo apt-get install -y docker.io
sudo systemctl enable --now docker
sudo mkdir -p /srv/deepfind/data
```

### 4. Get the code onto the VM

Either clone your GitHub repository:

```bash
cd /srv/deepfind
sudo git clone https://github.com/YOUR_USER/DeepFind.git app
```

or copy the folder from Windows:

```powershell
gcloud compute scp --recurse C:\Users\ivand\DeepFind deepfind:/srv/deepfind/app --zone=us-central1-a
```

### 5. Build and run DeepFind

```bash
cd /srv/deepfind/app
sudo docker build -t deepfind .

sudo docker run -d --restart=always --name deepfind \
  -p 127.0.0.1:7860:7860 \
  -v /srv/deepfind/data:/data \
  -e DEEPFIND_DB=/data/deepfind.db \
  -e DEEPFIND_SECRET='PASTE_A_LONG_RANDOM_VALUE' \
  -e DEEPFIND_TRUST_PROXY=1 \
  -e DEEPFIND_COOKIE_SECURE=1 \
  deepfind
```

The app binds only to localhost; Caddy exposes it to the internet.

### 6. Put Caddy in front for HTTPS

```bash
sudo apt-get install -y debian-keyring debian-archive-keyring apt-transport-https curl
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo apt-get update
sudo apt-get install -y caddy
```

Edit `/etc/caddy/Caddyfile`:

```caddyfile
yourdomain.com {
    reverse_proxy 127.0.0.1:7860
}
```

Reload and check:

```bash
sudo systemctl reload caddy
sudo systemctl status caddy
```

Caddy obtains and renews the TLS certificate automatically once DNS points at
the VM. Open `https://yourdomain.com`, create an account, and search.

### Google free-tier caveats

- The free `e2-micro` applies only in `us-central1`, `us-east1`, and
  `us-west1`, with a 30 GB standard disk.
- The free tier includes about 1 GB of outbound internet traffic per month
  for North America (excluding China and Australia). Serving many users can
  exceed that; watch the billing dashboard.
- A billing account is required even when usage stays inside the free tier.
- Keep the VM patched (`sudo apt-get upgrade`) and restrict SSH where you can.

---

## Why not a static host?

Netlify, Vercel, GitHub Pages, and similar platforms run short-lived
functions without persistent process memory. DeepFind needs:

- a single long-running process for the job queue and rate limiter,
- a writable filesystem for SQLite,
- outbound HTTP for the keyless search sources.

A container host with a disk (Render, Fly, Railway, a small VPS) satisfies
all three.

## Why not multiple regions?

The current design stores jobs and counters in memory and accounts in one
SQLite file. Running several regions would need Redis for jobs/limits and a
networked database (Postgres) for accounts. That is a deliberate next step,
not a configuration flag. A single region is still reachable worldwide.

## Before you invite people

- Set `DEEPFIND_SECRET` to a long random value so sessions survive restarts.
- Keep `DEEPFIND_COOKIE_SECURE=1` on any HTTPS host.
- Keep `DEEPFIND_TRUST_PROXY=1` behind Render/Fly/Cloudflare so per-IP
  limits see the real visitor.
- Keep one worker (`gunicorn.conf.py` enforces this).
- Consider `DEEPFIND_SIGNUP_LIMIT` and `DEEPFIND_SEARCH_LIMIT` if traffic is
  heavy.
- Datacenter IPs can be rate-limited by Bing or other sources. The app logs
  which source failed and continues, but results may be thinner than from a
  home connection.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| Build fails | Check the Render/Fly build log; `requirements.txt` must install cleanly on Linux. |
| 502 / service won't start | Confirm the process binds `0.0.0.0` and the platform's `PORT`. The Dockerfile and `gunicorn.conf.py` already do. |
| Everyone is logged out after deploy | `DEEPFIND_SECRET` changed. Set a fixed value. |
| Accounts disappear after restart | No persistent disk, or `DEEPFIND_DB` is not on the disk. Point it at `/var/data/deepfind.db` (Render) or `/data/deepfind.db` (Fly). |
| Health check fails | The path is `/api/health`; it should return `{"ok":true,...}`. |
| Searches vanish mid-poll | The service restarted or more than one instance is running. Keep one instance and a persistent disk. |
