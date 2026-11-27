# Task skeletons

One directory per stage, one per task: `<stage-id>/<task-id>/`, laid out as the files
will sit in the target project. `<project>` in a path or in a file stands for the
project's Python package and is substituted when `assembler scaffold` copies the files.
A file that already exists in the project is never overwritten.

A skeleton gives the module docstring (what to build and why, with the lesson section
to read), the signatures, and tests that fail until the code exists. It never gives the
bodies: writing them is the task. Boilerplate the curriculum does not teach (the CI
workflow, `pyproject.toml`) is given whole. A task with no directory here gets a stub
deliverable carrying the task's description. See docs/design.md §3.1, §4 and §5.3.
