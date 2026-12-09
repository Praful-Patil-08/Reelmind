# ReelMind development guidelines

- Work one phase at a time; Phase 1 is local JSON ingestion and exploration.
- Inspect the actual export before defining its schema or writing a parser.
- Explain engineering decisions before implementing them.
- Never modify the original export in `data/raw/`.
- Do not print personal record values or commit personal data, credentials, or notebook outputs.
- Keep Phase 1 limited to Python, Pandas, Jupyter, and the standard library.
- Do not introduce paid APIs, databases, or video acquisition during Phase 1.
- Keep the code small and explain it so the user can learn from it.
