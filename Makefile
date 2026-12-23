# Desktop LÖVE client settings (CALMCARDS_URL, optional CALMCARDS_API_KEY) can
# live in .env; values passed on the make command line win.
-include .env
export CALMCARDS_URL
export CALMCARDS_API_KEY

# Local development server settings: `make serve-local PORT=5003`.
# SERVE_HOST=0.0.0.0 makes the server reachable from other machines.
SERVE_HOST ?= 127.0.0.1
PORT ?= 5000
DEV_ENV = DATABASE_URL="sqlite:///$(CURDIR)/instance/dev.db" FLASK_SKIP_DOTENV=1 FLASK_DEBUG=1

.PHONY: install serve-local reset-local test test-js test-e2e install-e2e lint \
	build-css build-icons build-site serve-site deploy love love-demo love-demo-pair \
	blood blood-demo test-blood

install:
	uv sync

# Development server against instance/dev.db. Behind a reverse proxy, add
# TRUSTED_PROXY_COUNT=1 so pairing QR codes use the proxy's URL.
serve-local:
	mkdir -p instance
	$(DEV_ENV) uv run calmcards serve --host $(SERVE_HOST) --port $(PORT)

# Start over: a fresh instance/dev.db with an owner account and demo cards.
reset-local:
	mkdir -p instance
	rm -f instance/dev.db
	$(DEV_ENV) uv run calmcards init
	$(DEV_ENV) uv run python -m scripts.add_demo_cards
	$(DEV_ENV) uv run calmcards serve --host $(SERVE_HOST) --port $(PORT)

test:
	uv run pytest --ignore=tests/e2e/

test-js:
	@bash tests/js/run-js-unit-tests.sh

# Browser tests; HEADED=1 shows the browser, SLOWMO=500 slows it down.
test-e2e:
	uv run pytest tests/e2e/ -v

install-e2e:
	uv run playwright install chromium

lint:
	uvx ruff check .

# Recompile static/css/tailwind.css using the Tailwind standalone CLI (v3.4.x).
TAILWIND_BIN ?= tailwindcss
build-css:
	$(TAILWIND_BIN) -c tailwind.config.js -i static/css/tailwind.input.css -o static/css/tailwind.css --minify

# Regenerate the PNG/ICO favicons and app icons from static/icons/favicon.svg.
build-icons:
	uv run python -m scripts.build_icons

# Static GitHub Pages landing page and docs, served on SITE_PORT.
build-site:
	uv run python -m scripts.build_site

serve-site: build-site
	uv run python -m http.server $${SITE_PORT:-8090} --bind $(SERVE_HOST) --directory site

# Deploy to your server (rsync + create missing tables + restart the systemd
# service). Requires DEPLOY_HOST; see scripts/deploy.sh.
deploy:
	bash scripts/deploy.sh

# Desktop LÖVE client: against CALMCARDS_URL when set, otherwise via its setup
# screen. It pairs by QR code unless CALMCARDS_API_KEY is set.
love:
	love clients/love2d/lovegame

# LÖVE client against a disposable mock server with sample cards.
love-demo:
	@clients/love2d/run-demo.sh

love-demo-pair:
	@DEMO_PAIR=1 clients/love2d/run-demo.sh

# Experimental Blood desktop client (clients/blood/README.md) against CALMCARDS_URL and
# CALMCARDS_API_KEY. BLOOD_BIN and BLOOD_CC are detected when unset.
blood:
	@clients/blood/blood.sh run

# Blood client against the same disposable mock server as love-demo (port 18082).
blood-demo:
	@clients/blood/run-demo.sh

# Type check, headless tests (no window or GPU needed) and lint for the Blood client.
test-blood:
	@clients/blood/blood.sh check
	@clients/blood/blood.sh test
	@clients/blood/blood.sh lint
