"""Optional chart generation (requires matplotlib)."""
import argparse
import json
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", default="docs/validation", type=Path)
    args = parser.parse_args()
    data = json.loads((args.directory / "summary.json").read_text())
    order = ["nearest_available_ambulance", "fcfs", "shortest_feasible_greedy", "priority_greedy", "goldenlink_joint"]
    names = ["Nearest available", "FCFS", "Shortest feasible", "Priority greedy", "GoldenLink joint"]
    values = data["strategies"]
    fig, ax = plt.subplots(figsize=(10, 4.7), layout="constrained")
    y = np.arange(len(order))
    for offset, key, label, color in [(-.17, "median_care_seconds", "Median", "#155c72"), (.17, "p90_care_seconds", "90th percentile", "#d39a31")]:
        bar = ax.barh(y+offset, [values[k][key]/60 for k in order], height=.29, label=label, color=color)
        ax.bar_label(bar, fmt="%.1f", padding=4, fontsize=9)
    ax.set_yticks(y, names)
    ax.invert_yaxis(); ax.set_xlim(0, 51)
    ax.set_xlabel("Modeled time to appropriate care (minutes)")
    ax.set_title("GoldenLink vs four feasible dispatch rules", loc="left", weight="bold", pad=16)
    ax.text(0, -0.18, "50 seeded synthetic scenarios • 159 matched incidents • not observed emergency response times",
            transform=ax.transAxes, fontsize=9, color="#536475")
    ax.legend(loc="upper center", bbox_to_anchor=(.75, 1.10), ncol=2, frameon=False)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.grid(axis="x", alpha=.18); ax.set_axisbelow(True)
    fig.savefig(args.directory / "care_time_comparison.png", dpi=180, bbox_inches="tight")
    plt.close(fig)
    fig, ax = plt.subplots(figsize=(9, 4.3), layout="constrained")
    labels = ["Ambulance backup", "Responder backup", "Hospital backup", "Alternative route",
              "Ambulance shortage", "All hospital routes unavailable", "Capability mismatch"]
    keys = ["ambulance_failure_with_backup","responder_failure_with_backup","hospital_failure_with_backup",
            "single_route_blocked_with_alternative","ambulance_shortage","all_hospital_routes_unavailable","capability_mismatch"]
    measured = [data["stress_buckets"][k]["passed"] for k in keys]
    bars = ax.barh(np.arange(len(keys)), measured, color=["#155c72"]*4+["#d39a31"]*3)
    ax.bar_label(bars, labels=[f"{v}/5" for v in measured], padding=5)
    ax.set_yticks(np.arange(len(keys)), labels); ax.invert_yaxis(); ax.set_xlim(0,6)
    ax.set_xticks(range(6)); ax.set_xlabel("Stress cases meeting expected outcome")
    ax.set_title("Recovery when feasible; explicit infeasibility otherwise", loc="left", weight="bold", pad=16)
    ax.text(0,-.18,"35 seeded research-engine stress cases; blue = recovery, gold = escalation", transform=ax.transAxes,fontsize=9,color="#536475")
    ax.spines[["top","right","left"]].set_visible(False); ax.grid(axis="x",alpha=.18); ax.set_axisbelow(True)
    fig.savefig(args.directory / "stress_validation.png",dpi=180,bbox_inches="tight")
    plt.close(fig)

if __name__ == "__main__":
    main()
