"""Run the integrated synthetic research workflow.

From the repository root: ``python -m examples.final_research_workflow``.
The command writes a structured JSON report to ``results/`` by default.
"""

from goldenlink_intelligence.integration import main


if __name__ == "__main__":
    main()
