.DEFAULT_GOAL := help
.PHONY: help install format validate lint test

help: ## Show the targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN { FS = ":.*## " } { printf "  %-13s %s\n", $$1, $$2 }'

install: ## Install the locked Python environment and configure Git hooks
	uv sync --locked
	git config --local core.hooksPath .githooks

format: ## Fix lint findings and format the code
	uv run ruff check
	uv run ruff format

validate: lint test ## Check the lock file, lint, format, types, and tests without changing files

lint: ## Check the lock file, lint, format, and types of the Python code
	uv lock --check
	uv run ruff check --no-fix
	uv run ruff format --check
	uv run ty check

test: ## Run the Python tests in parallel, with coverage
	uv run pytest
