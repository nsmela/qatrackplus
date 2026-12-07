# QATrack+ Docker Deployment

This folder contains the Docker configuration for running QATrack+ in a modern, production-ready environment using Docker Compose V2.

Docker hosting is supported on **Linux only**: a Linux server with Docker Engine 23.0+ and Docker Compose 2.17+. Windows and Docker Desktop are not supported; on a Windows server, follow the Windows Server installation guide, which doesn't use Docker.

## Installing and running QATrack+

Please follow the Docker installation guide, "Installing & Deploying QATrack+ with Docker": [`docs/install/docker.rst`](../../docs/install/docker.rst) in this repository, or the Installation section of the [QATrack+ documentation](https://docs.qatrackplus.com/en/stable/). It covers setup, configuration (HTTPS, LDAPS, email), data and backups, day-to-day operation, updates and development.

The guide is the one set of instructions we keep up to date, so this README doesn't repeat its steps. Every setting in `.env` is also explained in `.env.example`.

`.env` holds your passwords and is ignored by git. Sites upgrading from 4.0.0 or 4.0.1, where it was tracked, follow the steps in the Docker upgrade guide ([from 4.0.0](../../docs/install/docker_upgrade_from_4_0.rst), [from 4.0.1](../../docs/install/docker_upgrade_from_4_0_1.rst)) before their first `git pull`.

## Directory Layout
- `compose.yaml`: The production-ready defaults.
- `compose.dev.yaml`: Development overlay that runs your checkout instead of the image's code. Not applied automatically.
- `compose.db-port.yaml`: Optional overlay that publishes PostgreSQL on `127.0.0.1` for a database client or an SSH tunnel. Off unless turned on in `.env`; see `.env.example`.
- `.env.example`: The documented template for `.env`, which holds your site's settings and passwords.
- `django/`: Multi-stage Dockerfile and entrypoint script for the Django app, and `init.sh`, which the `init` service runs on each `docker compose up` to give QATrack+'s data folders to the unprivileged user QATrack+ runs as.
- `nginx/`: NGINX image. It writes its server configuration at startup from `.env` (`ALLOWED_HOSTS`, `HTTP_OR_HTTPS` and the `NGINX_*` settings).
- `backup/`: A lightweight Alpine container that automatically runs database and media backups via cron, and provides the `restore-db` and `restore-media` commands.
- `site-requirements/`: Your own extra Python packages for calculation procedures; see the `README.md` there.

Two folders are created here on the server and are ignored by git: `backups/`, for the nightly backups (unless `QATRACK_BACKUPS_DIR` in `.env` names another folder), and `user-data/`, for your HTTPS certificate (`user-data/ssl`) and LDAPS CA certificate (`user-data/ldap`).
