# Serving a team over HTTPS

`zelles serve` listens on 127.0.0.1 by default: only the computer it runs on can open it. To let colleagues use it, leave it there and put a reverse proxy in front that speaks HTTPS. The proxy holds the certificate; les_zelles never faces the network itself.

## Before opening it

1. Give each person who may read the tenders a key of their own with `zelles users add NAME` (`--admin` for those who may delete), and keep the first administrator's key, printed at the first start, in a password manager. Set `ZELLES_API_KEY` only for scripts, to a long random value such as the output of `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
2. Keep the server on 127.0.0.1, the default, so that the proxy is the only way in.
3. Back up the data folder every night, and decide how long tenders are kept: see [Backups](../README.md#backups) and `ZELLES_RETENTION_DAYS`.

## Caddy

[Caddy](https://caddyserver.com) gets and renews its certificates by itself. With a public DNS name that points at this machine, and ports 80 and 443 open to the internet:

```caddyfile
zelles.example.com {
	reverse_proxy 127.0.0.1:8000
}
```

On an office network, with a name only the office DNS knows, Caddy signs the certificate with its own local authority:

```caddyfile
zelles.office.lan {
	tls internal
	reverse_proxy 127.0.0.1:8000
}
```

Browsers warn until each computer that opens the app trusts Caddy's root certificate, `pki/authorities/local/root.crt` in Caddy's data folder; installing it there is up to whoever runs those computers. A certificate from the company's own authority works too: `tls cert.pem key.pem`.

Caddy needs nothing more: it passes progress events on at once, sends `X-Forwarded-Proto`, and limits neither upload size nor answer time.

## nginx

```nginx
server {
    listen 443 ssl;
    server_name zelles.example.com;
    ssl_certificate     /etc/ssl/zelles/fullchain.pem;
    ssl_certificate_key /etc/ssl/zelles/privkey.pem;

    client_max_body_size 60m;  # nginx takes 1 MB by default; uploads go up to ZELLES_MAX_UPLOAD_MB (50)
    proxy_read_timeout 600s;   # a local model can take minutes to answer

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}

server {
    listen 80;
    server_name zelles.example.com;
    return 301 https://$host$request_uri;
}
```

Progress events pass unbuffered: the server marks them `X-Accel-Buffering: no`.

## A proxy elsewhere, or Docker

The server answers only requests whose `Host` header is a name it is known by: `localhost`, `127.0.0.1` and `::1` always, plus the names in `ZELLES_ALLOWED_HOSTS`. Behind a proxy, or when users reach the server by a network name or address, set it to what they type, for example `ZELLES_ALLOWED_HOSTS='["zelles.intra.example"]'`; without it every request through the proxy gets a 400. This stops a web page from reaching the server through a domain name of its own (DNS rebinding). A browser request that comes from another site's page is refused too, unless that site is in `ZELLES_CORS_ORIGINS`.

The server trusts `X-Forwarded-*` headers only from 127.0.0.1 and ::1. When the proxy runs on another machine, run `zelles serve --host 0.0.0.0` behind a firewall that lets only the proxy reach port 8000, and set `FORWARDED_ALLOW_IPS` to the proxy's address.

The Compose file runs the app with a read-only file system (only the data volume and two memory-backed scratch folders are writable), no Linux capability, no way to gain one, and limits on memory, CPU and processes. Set `ZELLES_MEMORY` (default `4g`) and `ZELLES_CPUS` (default `4`) in `.env` to fit the machine. The Ollama container publishes no port.

In Docker, `compose.yaml` publishes the port on 127.0.0.1 only, and a proxy on the host reaches the container from a Docker network address. Put `FORWARDED_ALLOW_IPS=*` in `.env`: only this machine can reach that port.

## What the server adds itself

Every response says `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY` and `Referrer-Policy: no-referrer`. The web UI's content security policy lets it load nothing from elsewhere; the API docs at `/docs`, which load Swagger UI from a CDN, have none. API answers carry `Cache-Control: no-store`, so tender text and pages stay out of the browser's disk cache. Once HTTPS works for good, have the proxy add `Strict-Transport-Security`: `header Strict-Transport-Security max-age=31536000` in Caddy, `add_header Strict-Transport-Security "max-age=31536000" always;` in nginx.
