PYTHON ?= $(or $(wildcard .venv/bin/python),python3)

.PHONY: demo test
demo:
	@$(PYTHON) -m assistant

test:
	$(PYTHON) -m pytest -q

.PHONY: demo-security
demo-security:
	@$(PYTHON) -m demo_security
