# Queue API load-test report

## Host-run measurement

The Docker Compose acceptance check could not run because Docker is not installed (`docker: command not found`). To still measure the API path, the same FastAPI application was run locally with Uvicorn against the project's existing baseline database. This measures the application on this host, not container performance.

```sh
/tmp/neurahack-step5-venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Health check:

```sh
curl --fail --show-error --silent --include http://127.0.0.1:8000/health
```

Result: HTTP 200; `db_ok=true`, 8 DMAs, 6 quarantined rows.

Load command:

```sh
/tmp/neurahack-step5-venv/bin/python tests/load_test.py --url http://127.0.0.1:8000/api/queue --workers 20 --duration 30
```

Output:

```text
Target: http://127.0.0.1:8000/api/queue
Workers: 20
Elapsed seconds: 30.23
Total requests: 1,479
Requests/second: 48.93
p50 latency: 406.05 ms
p95 latency: 442.68 ms
p99 latency: 484.23 ms
Errors: 0
Error rate: 0.0%
```

Environment: Ubuntu 26.04, Python 3.14.4, 8 logical CPU cores, 6.9 GiB RAM. The database had 8 DMAs, 465 metrics (448 generated and 17 original), and 6 quarantined rows. Results are specific to this local host and are not a production capacity claim.

## Docker Compose follow-up

The required `docker compose up --build api` command was attempted but could not start because the Docker executable is absent. Image build, Compose healthcheck, and containerized load-test acceptance remain unverified. On a Docker-enabled machine, run:

```sh
docker compose up --build api
curl -i http://localhost:8000/health
python tests/load_test.py --url http://localhost:8000/api/queue --workers 20 --duration 30
```
