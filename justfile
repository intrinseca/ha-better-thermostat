# justfile for Better Thermostat (Virtual) integration

PORT := "8124"
IMAGE_NAME := "better-thermostat-sandbox"
CONTAINER_NAME := "ha-sandbox"

# List all available recipes
default:
    @just --list

# Synchronize python dependencies using uv
sync:
    uv sync --dev

# Run pytest unit tests
test:
    uv run pytest

# Lint and check formatting with Ruff, and validate Home Assistant configuration
lint: check-config hassfest
    uv run ruff check custom_components/ tests/
    uv run ruff format --check custom_components/ tests/

# Run Home Assistant configuration check inside the container
check-config:
    docker compose run --rm homeassistant hass -c /config --script check_config

# Validate integration metadata using Home Assistant's Hassfest linter
hassfest:
    docker run --rm -v "$(pwd)":/github/workspace -v /github/workspace/.venv ghcr.io/home-assistant/hassfest:latest

# Validate repository metadata using HACS validation action (requires GITHUB_TOKEN env var)
hacs-validate:
    docker run --rm \
      -v "$(pwd)":/github/workspace \
      -e GITHUB_WORKSPACE=/github/workspace \
      -e GITHUB_REPOSITORY="intrinseca/ha-better-thermostat" \
      -e INPUT_CATEGORY="integration" \
      -e GITHUB_TOKEN="${GITHUB_TOKEN}" \
      -e INPUT_GITHUB_TOKEN="${GITHUB_TOKEN}" \
      ghcr.io/hacs/action:main

# Format code with Ruff
format:
    uv run ruff check --fix custom_components/ tests/
    uv run ruff format custom_components/ tests/

# Build the Home Assistant Docker sandbox image
build:
    docker compose build

# Run the Docker sandbox container
run:
    docker compose up -d
    @echo "Home Assistant is starting up on http://localhost:{{PORT}}"

# Run Compose Watch to sync changes in real-time
watch:
    docker compose watch

# Stop and remove the Docker sandbox container
stop:
    docker compose down

# View logs of the Docker sandbox container
logs:
    docker compose logs -f
