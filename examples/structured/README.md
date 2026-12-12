# Structured examples (PROBLEMS.md §878)

The examples a structured writer (myFAM, DailyFAM, Trending, Start here, push)
is shown instead of the long examples in `examples/`. Each is one JSON file:
`query` and `script`, the object in the order the writer answers it - angle,
lede, nut_graf, body_points, body, close.

Every sentence is taken from a vetted example in `examples/` (settled facts
only), cut to the structured limits in `episode_length_config.json`: none over
the target length (225 words), one deliberately short - a thin body is fine.
`tests/test_structured_script.py` checks every file against the limits.
