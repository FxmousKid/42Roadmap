# 42Roadmap
#
#   make            run the server on http://localhost:4242 with the dev login on (database: var/dev.sqlite)
#   make test       Python tests (tests/) and front-end tests (web/js/*.test.js)
#   make data       regenerate data/catalog.json and data/rncp.json
#   make docker     build the container image
#   make publish    pull, test, push and deploy main on Coolify (see docs/deploy.md §7)
#   make clean      remove Python caches
#
# Variables: PORT=4242  DB=var/dev.sqlite  PY=python3  IMAGE=42roadmap

PY    ?= python3
PORT  ?= 4242
DB    ?= var/dev.sqlite
IMAGE ?= 42roadmap

.DEFAULT_GOAL := run
.PHONY: run test data docker publish clean help

run:
	ROADMAP_DEV_LOGIN=1 ROADMAP_BASE_URL=http://localhost:$(PORT) PORT=$(PORT) ROADMAP_DB=$(DB) $(PY) -m server

test:
	$(PY) -m unittest discover -s tests -v
	node --test 'web/js/*.test.js'

data:
	$(PY) scripts/gen_catalog.py
	$(PY) scripts/gen_rncp.py

docker:
	docker build -t $(IMAGE) .

publish:
	scripts/publish.sh

clean:
	find . -name __pycache__ -type d -prune -exec rm -rf {} +

help:
	@sed -n '2,10p' Makefile | sed 's/^# \{0,1\}//'
