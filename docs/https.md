# HTTPS for your own server

The README's Quick start runs the app alone, over plain HTTP. For HTTPS, use the
repository's `docker-compose.yml` instead. It puts [Caddy](https://caddyserver.com/)
in front of the app, and Caddy gets and renews a free Let's Encrypt certificate for
`SITE_DOMAIN` by itself. There are two ways it can prove to Let's Encrypt that the
domain is yours; pick the one that fits how people will reach the site.

## Get the files

```bash
git clone https://github.com/cmcs/coachmydata.git coachmydata-https
cd coachmydata-https
cp .env.example .env
mkdir -p data
```

**Coming from the Quick start?** Bring your data. In the Quick start's
folder, stop the app and copy its `data` folder into the new one (change the path if
you put it somewhere else):

```bash
docker compose down
cp -r data/. ../coachmydata-https/data/      # sudo, if it says permission denied
```

Any settings you added to the Quick start's file go in `.env`, apart from
`PLAIN_HTTP`: leave that out, so logins need HTTPS.

Then follow one of the sections below. Each ends with:

```bash
docker compose pull app      # the ready-made image
docker compose up -d         # builds Caddy the first time
```

To run the code you've cloned instead of the ready-made image, fetch the submodule
(`git submodule update --init`) and use `docker compose up -d --build`.

## The default: a public site (`Caddyfile`)

Use this when the site is reachable from the internet.

1. A domain (or subdomain) whose DNS points at your server's public IP.
2. Ports 80 and 443 forwarded to the server. Let's Encrypt connects on port 80
   or 443 to check the domain.
3. In `.env`: `SITE_DOMAIN=coach.example.com`
4. `docker compose pull app`, then `docker compose up -d`

Nothing else: `Caddyfile` uses Caddy's automatic HTTPS.

## Home network only: a DNS challenge (`Caddyfile.route53`)

Use this when the site should only be reachable on your own network (or over a
VPN), with no ports open to the internet. Caddy proves the domain is yours by
writing a temporary DNS record instead, so the domain needs a DNS provider Caddy
can edit. `Caddyfile.route53` does this with AWS Route53, which is what the
project's own server uses:

1. The domain's DNS hosted in Route53, plus an IAM user whose keys can change
   records in that hosted zone: the policy is in the
   [route53 plugin's README](https://github.com/caddy-dns/route53).
2. Your local DNS (router, Pi-hole, ...) resolving `SITE_DOMAIN` to the server's
   LAN IP.
3. In `.env`:
   ```
   SITE_DOMAIN=coach.example.com
   CADDYFILE=Caddyfile.route53
   AWS_ACCESS_KEY_ID=...
   AWS_SECRET_ACCESS_KEY=...
   AWS_REGION=eu-west-1
   ```
4. `docker compose pull app`, then `docker compose up -d`

`Dockerfile.caddy` builds Caddy with the
[route53 plugin](https://github.com/caddy-dns/route53). For another DNS provider
(Cloudflare, ...), add its plugin from <https://github.com/caddy-dns> to the
`xcaddy build` line in `Dockerfile.caddy`, and copy `Caddyfile.route53` with that
provider's `dns` line and settings.

## No domain: plain HTTP at home (`Caddyfile.http`)

The Quick start already does this without Caddy, on port 5001. This is the same with
Caddy in front, on port 80, for your home network only. In `.env`:

```
CADDYFILE=Caddyfile.http
```

Then `docker compose pull app` and `docker compose up -d`, and open
`http://<the server's address>`. The site is on port 80, and the app lets login
cookies work without HTTPS.

Nothing is encrypted on the way: others on the network could read what you send,
your Garmin password included. Never forward port 80 to the internet with this.
Google sign-in needs HTTPS, so change this setting when you move to it.

## Your own reverse proxy

If you already run a reverse proxy, you don't need Caddy: use the Quick start's file,
change `PLAIN_HTTP=1` in it to `PLAIN_HTTP=0` so logins need HTTPS, and point your
proxy at port 5001. The proxy must set `X-Forwarded-Proto` and `X-Forwarded-Host`, so Google
sign-in returns to the right `https://` address.
