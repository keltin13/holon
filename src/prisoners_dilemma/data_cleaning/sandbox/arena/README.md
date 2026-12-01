# Import pipeline maintenance

`match.json` lists the workers' models, implementations, and pipeline assignments. Each worker receives its pipeline's instructions. The source files and instructions for both workers are available here for inspection.

`environment.py` implements the prepared repairs and acceptance checks. The runner resolves a deployment from the two workers' separately submitted repairs.
