# The golden dataset

Stage 5, task "Build the golden dataset" (lesson 5, §2). Labelled inputs with expected
outputs, covering the failure modes you have seen, not only the happy path. Each item
has an id, the input (or a path to it), what a correct output must contain, what it
must not, and a reference output for the semantic layer and the judge. Keep the set
small enough to read in one sitting and honest enough that a wrong output fails it.

Files in this directory:

- `<task>.yaml`: one file per evaluated task (the extraction, the findings), items as
  above. A new item needs a reference output and at least one deterministic check.
- `retrieval.yaml`: queries with the source that must come back (stage 3).
- `labels.yaml`: your own verdicts on one run's outputs, for judge calibration (next
  task).

Where items come from: the defects the design document enumerates (one item each),
then every failure the service shows in use (one item each, the day it is seen), then
the paraphrases that fooled the cache or the retriever.
