.PHONY: db test suite suite-audio report gate psql

db:            ## start Postgres (port 55450)
	docker compose up -d --wait db

test:          ## unit tests, no keys needed
	uv run pytest -q

suite: db      ## 30 personas over the text channel, then score and gate
	scripts/suite.sh text

suite-audio: db  ## real audio through Deepgram + TTS (uses credits; pick personas with P="-p p01 -p p02")
	scripts/suite.sh audio --concurrency 2 $(P)

report:        ## open the last report
	open reports/latest.html

psql:
	docker compose exec db psql -U cqa cqa
