# HTTPS for your own server

The Docker setup (`docker-compose.yml`) puts [Caddy](https://caddyserver.com/) in
front of the app. Caddy gets and renews a free Let's Encrypt certificate for
`SITE_DOMAIN` by itself. There are two ways it can prove to Let's Encrypt that
the domain is yours; pick the one that fits how people will reach the site. To
start without a domain, there's also plain HTTP for a home network.

## The default: a public site (`Caddyfile`)

Use this when the site is reachable from the internet.

1. A domain (or subdomain) whose DNS points at your server's public IP.
2. Ports 80 and 443 forwarded to the server. Let's Encrypt connects on port 80
   or 443 to check the domain.
3. In `.env`: `SITE_DOMAIN=coach.example.com`
4. `docker compose up -d --build`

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
4. `docker compose up -d --build`

`Dockerfile.caddy` builds Caddy with the
[route53 plugin](https://github.com/caddy-dns/route53). For another DNS provider
(Cloudflare, ...), add its plugin from <https://github.com/caddy-dns> to the
`xcaddy build` line in `Dockerfile.caddy`, and copy `Caddyfile.route53` with that
provider's `dns` line and settings.

## No domain: plain HTTP at home (`Caddyfile.http`)

The quickest start, for your home network only. In `.env`:

```
CADDYFILE=Caddyfile.http
```

Then `docker compose up -d --build` and open `http://<the server's address>`. The
site is on port 80, and the app lets login cookies work without HTTPS.

Nothing is encrypted on the way: others on the network could read what you send,
your Garmin password included. Never forward port 80 to the internet with this.
Google sign-in needs HTTPS, so change this setting when you move to it.

## Your own reverse proxy

If you already run a reverse proxy, you can leave Caddy out: run only the `app`
service, publish port 5001, and point your proxy at it. The proxy must set
`X-Forwarded-Proto` and `X-Forwarded-Host`, so Google sign-in returns to the
right `https://` address.
