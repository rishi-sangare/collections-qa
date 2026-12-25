MIN_ACC ?= 0.6   # local floor: the 7B baseline scores 0.68

.PHONY: db llm-mac llm-ollama test suite suite-audio report gate psql

db:            ## start Postgres (port 55450)
	docker compose up -d --wait db

llm-mac:       ## local LLM on Apple Silicon, no key (OpenAI-compatible, port 8100)
	uvx --from mlx-lm mlx_lm.server --model mlx-community/Qwen2.5-7B-Instruct-4bit --port 8100

llm-ollama:    ## local LLM in Docker, no key (OpenAI-compatible, port 11434)
	docker run -d --name cqa-ollama -p 11434:11434 -e OLLAMA_CONTEXT_LENGTH=8192 ollama/ollama
	docker exec cqa-ollama ollama pull qwen2.5:7b

test:          ## unit tests, no keys needed
	uv run pytest -q

suite: db      ## 30 personas over the text channel, then score and gate
	GATE_ARGS="--min-slot-accuracy $(MIN_ACC)" scripts/suite.sh text --concurrency 1 $(P)

suite-audio: db  ## real audio through Deepgram + TTS (uses credits; pick personas with P="-p p01 -p p02")
	scripts/suite.sh audio --concurrency 2 $(P)

report:        ## open the last report
	open reports/latest.html

psql:
	docker compose exec db psql -U cqa cqa
