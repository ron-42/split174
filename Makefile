.PHONY: up dev down logs test check monitor backup restore chaos label eval record

COMPOSE = docker compose --profile test --profile tools --profile monitoring

up: .env
	docker compose up --build --detach --wait
	@echo "Split174 is running at http://localhost:8080"

dev: .env
	docker compose -f docker-compose.yml -f compose.dev.yml up --build

# Keeps your data. Nothing here deletes it.
down:
	$(COMPOSE) down

logs:
	docker compose logs --follow --tail 100

test:
	docker compose --profile test build test
	docker compose --profile test run --rm --no-deps test

# Outside-in checks and browser tests, on a separate copy of the stack in test mode.
# Your data and your keys are not used.
check:
	python3 scripts/check.py

monitor: .env
	@python3 scripts/check_env.py monitoring
	docker compose --profile monitoring up --build --detach --wait
	@echo "Grafana is running at http://localhost:3000 (user: admin)"

backup:
	@mkdir -p backups
	@python3 scripts/backup.py

# make restore FILE=backups/<name>.db, then make up. Never overwrites a database.
restore: .env
	@python3 scripts/restore.py $(FILE)

# Breaks things on purpose, in its own copy of the stack.
chaos:
	python3 scripts/chaos.py

# Labelling is done by a person.
label: .env
	docker compose --profile tools run --rm --build tools python -m evals.label

# These call paid models and ask first. TUNING=1 uses only the tuning set.
eval: .env
	docker compose --profile tools run --rm --build tools python -m evals.run $(if $(TUNING),--tuning)

record: .env
	docker compose --profile tools run --rm --build tools python -m evals.record

.env:
	@echo "No .env file yet. Run: cp .env.example .env" && exit 1
