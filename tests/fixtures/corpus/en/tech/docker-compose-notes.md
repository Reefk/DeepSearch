# Docker Compose notes

Docker Compose describes a group of containers in one file, `compose.yaml`, so that a whole application starts with one command.

## Services

Each entry under `services:` is one container: an image or a build context, ports, environment, and a command. Services reach each other by service name, for example `db:5432`, because Compose creates a private network for the project.

## Volumes

Database data must live in a volume, or it disappears with the container.

```yaml
services:
  db:
    image: postgres:16
    volumes:
      - dbdata:/var/lib/postgresql/data
volumes:
  dbdata:
```

## Environment files

Keep settings out of the main file with `env_file: .env` and add `.env` to `.gitignore`. Use a committed `.env.example` to show which variables exist.

## depends_on and health checks

`depends_on` only controls the start order. To wait until a service is really ready, add a `healthcheck` and use `condition: service_healthy`:

```yaml
  api:
    depends_on:
      db:
        condition: service_healthy
```

## Commands I use every day

- `docker compose up -d` starts everything in the background.
- `docker compose logs -f` follows the logs of all services.
- `docker compose ps` shows what is running.
- `docker compose down` stops and removes the containers.

**Warning:** `docker compose down -v` also deletes the volumes, so the database data is gone. Never run it on a machine that holds data you care about.
