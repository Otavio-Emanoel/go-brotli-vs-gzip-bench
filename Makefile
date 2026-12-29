.PHONY: bench charts all

all: bench charts

bench:
	go run ./cmd/bench

charts:
	python3 scripts/generate_charts.py
