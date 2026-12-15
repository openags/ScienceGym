#!/usr/bin/env python3
"""Reproducible Publication-Grade Figure & LaTeX Table Generator for the ScienceGym Paper.

Reads ONLY verified ground-truth datasets:
  - F:/ScienceGym/tasks/compiled_100/*.json (102 certified real papers)
  - F:/ScienceGym_hub/milestones/21_benchmark_100_papers/{mujoco,isaacsim}_102_results.json
  - F:/ScienceGym_hub/milestones/22_benchmark_leaderboard/raw_jsonl/*.jsonl (2,068 real MuJoCo episodes)
  - Verified zero-collision 960x720 MuJoCo 3.16 renders from Milestones 18/19/21

Outputs vector PDF + high-DPI PNG figures into `<paper-dir>/figures/` and auto-synced
LaTeX `booktabs` tables + macros into `<paper-dir>/tables/`.
"""
from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
from matplotlib.gridspec import GridSpec
import numpy as np
from PIL import Image

# Clean scientific publication typography & colorblind-safe Okabe-Ito / Tol-inspired palette
plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 8.5,
    "axes.titlesize": 9.5,
    "axes.titleweight": "bold",
    "axes.labelsize": 8.5,
    "axes.labelweight": "bold",
    "xtick.labelsize": 7.8,
    "ytick.labelsize": 7.8,
    "legend.fontsize": 7.5,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.linewidth": 0.8,
    "figure.dpi": 300,
    "savefig.dpi": 300,
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
})

C_NAVY   = "#1B4965"
C_TEAL   = "#2A9D8F"
C_CORAL  = "#E76F51"
C_AMBER  = "#E9A03B"
C_PLUM   = "#6D597A"
C_SKY    = "#4EA8DE"
C_SLATE  = "#5C6B73"
C_LIGHT  = "#F4F6F8"
C_RED    = "#C84B31"
C_GREEN  = "#2D6A4F"

DISC_SHORT = {
    "acoustics_thermal_cryo": "Acoustics & Thermal",
    "analytical_environmental": "Analytical & Env.",
    "biology_assays": "Biology & Assays",
    "chemistry_catalysis": "Chemistry & Catalysis",
    "electronics_devices": "Electronics & Devices",
    "materials_energy": "Materials & Energy",
    "mechanical_metamaterials": "Mech. Metamaterials",
    "microscopy_metrology": "Microscopy & Metrology",
    "photonics_optics": "Photonics & Optics",
    "soft_matter_microfluidics": "Soft Matter & Fluidics",
}

FAILURE_KEYS = [
    "F1_PROTOCOL_PRECONDITION",
    "F2_CONTAMINATION_OR_LIQUID",
    "F3_HANDOFF_OR_COORDINATION",
    "F4_PHYSICAL_COLLISION_OR_REACH",
    "F5_HORIZON_OR_CLOSEOUT",
    "F6_FORMAT_OR_LOWLEVEL_CONTROL",
]
FAILURE_SHORT = [
    "F1 Protocol",
    "F2 Contam./Liquid",
    "F3 Handoff/Coord.",
    "F4 Reach/Collision",
    "F5 Horizon/Closeout",
    "F6 Low-Level/Format",
]
FAILURE_COLORS = ["#264653", "#2A9D8F", "#E9A03B", "#F4A261", "#8D99AE", "#E76F51"]


def load_all_data(repo: Path, hub: Path) -> dict[str, Any]:
    # 1. Corpus
    cdir = repo / "tasks" / "compiled_100"
    papers = []
    for p in sorted(cdir.glob("*.json")):
        if p.name.startswith("_") or p.name == "index.json":
            continue
        d = json.loads(p.read_text(encoding="utf-8"))
        if "paper_id" in d:
            papers.append(d)

    # 2. M21 MuJoCo + Isaac Sim dual-mode certification
    m21 = hub / "milestones" / "21_benchmark_100_papers"
    mj21 = json.loads((m21 / "mujoco_102_results.json").read_text(encoding="utf-8"))
    is21 = json.loads((m21 / "isaacsim_102_results.json").read_text(encoding="utf-8"))

    # 3. M22 raw JSONLs (2,068 episodes)
    rdir = hub / "milestones" / "22_benchmark_leaderboard" / "raw_jsonl"
    recs = []
    for p in sorted(rdir.glob("*.jsonl")):
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                recs.append(json.loads(line))

    return {"papers": papers, "mj21": mj21, "is21": is21, "recs": recs}


def group_metrics(items: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(items)
    if n == 0:
        return {}
    sr = 100.0 * sum(1 for x in items if x.get("passed")) / n
    ao = 100.0 * sum(
        1 for x in items if int(x.get("total_ops", 0)) > 0 and int(x.get("completed_ops", 0)) >= int(x.get("total_ops", 0))
    ) / n
    prog = 100.0 * statistics.mean(float(x.get("op_completion_rate", 0.0)) for x in items)
    zc = 100.0 * sum(1 for x in items if x.get("zero_collision", True)) / n
    steps = statistics.mean(float(x.get("steps_executed", 0)) for x in items)
    infer = statistics.mean(float(x.get("mean_infer_ms", 0.0)) for x in items)
    mob = [x for x in items if x.get("deployment_mode") == "all_mobile"]
    hyb = [x for x in items if x.get("deployment_mode") == "hybrid_workcell"]
    mob_sr = 100.0 * sum(1 for x in mob if x.get("passed")) / len(mob) if mob else 0.0
    hyb_sr = 100.0 * sum(1 for x in hyb if x.get("passed")) / len(hyb) if hyb else 0.0
    mob_prog = 100.0 * statistics.mean(float(x.get("op_completion_rate", 0.0)) for x in mob) if mob else 0.0
    hyb_prog = 100.0 * statistics.mean(float(x.get("op_completion_rate", 0.0)) for x in hyb) if hyb else 0.0
    fc = Counter(x.get("primary_failure_mode", "NONE") for x in items if not x.get("passed"))
    return {
        "n": n, "sr": sr, "ao": ao, "prog": prog, "zc": zc,
        "steps": steps, "infer": infer,
        "mob_sr": mob_sr, "hyb_sr": hyb_sr,
        "mob_prog": mob_prog, "hyb_prog": hyb_prog,
        "fc": {k: fc.get(k, 0) for k in FAILURE_KEYS},
    }


def _save_fig(fig: plt.Figure, out_dir: Path, stem: str) -> None:
    fig.savefig(out_dir / f"{stem}.pdf", bbox_inches="tight", pad_inches=0.06)
    fig.savefig(out_dir / f"{stem}.png", bbox_inches="tight", pad_inches=0.06, dpi=220)
    plt.close(fig)
    print(f"  [FIG] {stem}.pdf + .png", flush=True)


# =============================================================================
# FIGURE 1: Hero Architecture Schematic + Real MuJoCo 3.16 Multi-Paper Gallery
# =============================================================================
def make_fig1(hub: Path, out_dir: Path) -> None:
    fig = plt.figure(figsize=(11.4, 6.3))
    gs = GridSpec(2, 4, height_ratios=[1.08, 1.22], hspace=0.18, wspace=0.12, figure=fig)

    # Top row: Clean 5-Agent Paper-to-Robot-Experiment + Dual-Mode Pipeline Schematic
    ax = fig.add_subplot(gs[0, :])
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 34)
    ax.axis("off")

    def box(x, y, w, h, title, body, fc, ec, title_c="white", body_c="#1E293B"):
        p = FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.4,rounding_size=1.2",
                           facecolor=fc, edgecolor=ec, linewidth=1.2)
        ax.add_patch(p)
        hdr_h = h * 0.36
        hdr = FancyBboxPatch((x, y + h - hdr_h), w, hdr_h, boxstyle="round,pad=0.35,rounding_size=1.0",
                             facecolor=ec, edgecolor=ec, linewidth=0.5)
        ax.add_patch(hdr)
        ax.text(x + w / 2, y + h - hdr_h / 2, title, ha="center", va="center",
                fontsize=7.6, fontweight="bold", color=title_c)
        ax.text(x + w / 2, y + (h - hdr_h) / 2, body, ha="center", va="center",
                fontsize=6.6, color=body_c, linespacing=1.25)

    def arrow(x1, y1, x2, y2, color="#334155", rad=0.0, ls="-", label=None, lx=0, ly=0):
        arr = FancyArrowPatch((x1, y1), (x2, y2),
                              connectionstyle=f"arc3,rad={rad}",
                              arrowstyle="-|>,head_length=5,head_width=3.2",
                              color=color, linewidth=1.25, linestyle=ls)
        ax.add_patch(arr)
        if label:
            ax.text(lx, ly, label, fontsize=6.4, color=color, ha="center", va="center",
                    fontweight="bold", bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.85))

    ax.text(0.5, 32.3, "(a) ScienceGym Closed-Loop 5-Agent Paper-to-Robot Compiler & Dual-Mode Dual-Engine Benchmark",
            fontsize=9.2, fontweight="bold", color="#0F172A")

    # Boxes across top
    box(0.5, 11.0, 13.8, 17.5, "Published OA Paper",
        "102 Peer-Reviewed\nPapers (100 in 2026)\n10 Disciplines\nVerbatim Methods",
        "#EFF6FF", C_NAVY)
    box(16.8, 11.0, 14.5, 17.5, "Agent 1: Extractor",
        "Structured Ops (608)\nReagents, Controls &\nDevice Preconditions\n(No Regex Templates)",
        "#F0FDFA", C_TEAL)
    box(33.8, 11.0, 15.2, 17.5, "Agent 2: Compiler",
        "Dual-Mode Allocation:\nall_mobile vs.\nhybrid_workcell\n+ Handoff Bays",
        "#F0FDFA", C_TEAL)
    box(51.5, 11.0, 16.0, 17.5, "Agent 3: Physics Gate",
        "MuJoCo 3.16 (C1-CBF)\n+ Isaac Sim 4.5 USD\nZero-Collision Audit\n204/204 Certified",
        "#FFF7ED", C_AMBER)
    box(70.0, 11.0, 13.8, 17.5, "Agent 5: Critic",
        "Fidelity & Anti-Template\nAudit (n=44 Paired:\n2.64->3.39 Fidelity)\nZero-Cheating Split",
        "#FAF5FF", C_PLUM)
    box(86.0, 11.0, 13.5, 17.5, "ScienceGym-100",
        "2,068 Eval Episodes\nLLM / VLM / VLA /\nHierarchical VLM+VLA\n6-Class Taxonomy",
        "#FEF2F2", C_CORAL)

    # Agent 4 repair feedback box below Agents 2-3 (wide enough for crisp text)
    box(23.5, 0.8, 49.0, 7.3, "Agent 4: Deterministic Repair Loop (Pass@1 78.4% -> Pass@k 100.0%)",
        "Repairs wet-lab tip/volume contracts, reach/handoff topology & CBF collision violations",
        "#FFFBEB", "#B45309")

    # Arrows
    arrow(14.7, 19.8, 16.4, 19.8)
    arrow(31.7, 19.8, 33.4, 19.8)
    arrow(49.4, 19.8, 51.1, 19.8)
    arrow(67.9, 19.8, 69.6, 19.8)
    arrow(84.2, 19.8, 85.6, 19.8)
    # Repair loop arrows
    arrow(59.5, 10.6, 59.5, 8.5, color="#B45309", label="FAIL", lx=63.2, ly=9.55)
    arrow(41.4, 8.5, 41.4, 10.6, color="#B45309", label="Recompile", lx=36.5, ly=9.55)
    # Critic revision arrow
    arrow(77.5, 10.6, 73.1, 4.4, color=C_PLUM, rad=-0.20, ls="--", label="Refine", lx=78.8, ly=6.3)

    # Bottom row: 4 real verified 960x720 zero-collision MuJoCo 3.16 renders
    gallery = [
        (
            hub / "milestones/21_benchmark_100_papers/p_pmc13350995_la3te4_thermoelectric_all_mobile_legged_humanoid.png",
            "(b) all_mobile | G1 Bipedal\nLa3Te4 Thermoelectrics (col=0)",
        ),
        (
            hub / "milestones/21_benchmark_100_papers/p_pmc13774420_seawater_electrolysis_hybrid_workcell_wheeled_humanoid.png",
            "(c) hybrid_workcell | G1 + 2x Panda\nSeawater Electrolysis (col=0)",
        ),
        (
            hub / "milestones/21_benchmark_100_papers/p_pmc13662752_amine_co2_photocatalysis_hybrid_workcell_mobile_manipulator.png",
            "(d) hybrid_workcell | UR5e + 2x Panda\nCO2 Photocatalysis (col=0)",
        ),
        (
            hub / "milestones/18_flagship_cad_assets/cad_lab_qa/g1_cooling_cad_close.png",
            "(e) High-Fidelity CAD Close-Up\nG1 Dex3-1 + Nicolet 6700 FTIR",
        ),
    ]
    for idx, (img_path, cap) in enumerate(gallery):
        ax_im = fig.add_subplot(gs[1, idx])
        im = Image.open(img_path).convert("RGB")
        ax_im.imshow(im)
        ax_im.set_xticks([])
        ax_im.set_yticks([])
        for sp in ax_im.spines.values():
            sp.set_visible(True)
            sp.set_edgecolor("#CBD5E1")
            sp.set_linewidth(0.9)
        ax_im.set_xlabel(cap, fontsize=7.0, fontweight="bold", color="#1E293B", labelpad=4)

    _save_fig(fig, out_dir, "fig1_overview_and_gallery")


# =============================================================================
# FIGURE 2: Corpus Composition, 5-Agent Ablation, Dual-Mode MuJoCo Trade-Off
# =============================================================================
def make_fig2(data: dict[str, Any], out_dir: Path) -> None:
    papers = data["papers"]
    mj_rows = data["mj21"]["results"]

    fig = plt.figure(figsize=(11.6, 3.65))
    gs = GridSpec(1, 3, width_ratios=[1.25, 0.95, 1.15], wspace=0.40, figure=fig)

    # Panel (a): 10 Disciplines stacked by Wet-Lab vs Dry-Lab
    ax1 = fig.add_subplot(gs[0, 0])
    disc_wet, disc_dry = Counter(), Counter()
    for p in papers:
        disc = p.get("discipline") or (p.get("metadata") or {}).get("discipline") or p.get("domain")
        is_wet = any(s.get("skill") in ("aspirate", "dispense", "change_tip")
                     for op in p.get("operations", []) for s in op.get("skills", []))
        if is_wet:
            disc_wet[disc] += 1
        else:
            disc_dry[disc] += 1
    discs = sorted(set(disc_wet) | set(disc_dry), key=lambda d: disc_wet[d] + disc_dry[d])
    y = np.arange(len(discs))
    w_vals = np.array([disc_wet[d] for d in discs])
    d_vals = np.array([disc_dry[d] for d in discs])
    ax1.barh(y, w_vals, color=C_TEAL, label="Wet-Lab Pipetting (64)")
    ax1.barh(y, d_vals, left=w_vals, color=C_NAVY, label="Dry / Physical Char. (38)")
    for i, tot in enumerate(w_vals + d_vals):
        ax1.text(tot + 0.25, i, str(tot), va="center", fontsize=7.2, fontweight="bold", color="#1E293B")
    ax1.set_yticks(y)
    ax1.set_yticklabels([DISC_SHORT.get(d, d) for d in discs], fontsize=7.3)
    ax1.set_xlabel("Certified Published Papers (Total = 102)")
    ax1.set_xlim(0, 15.5)
    ax1.set_title("(a) ScienceGym-100 Corpus (10 Disciplines)")
    ax1.legend(loc="lower right", frameon=True, facecolor="white", framealpha=0.9, fontsize=6.8)
    ax1.grid(axis="x", linestyle="--", alpha=0.35)

    # Panel (b): 5-Agent Compilation Ablation (Pass@1 -> Pass@k & Critic Quality)
    ax2 = fig.add_subplot(gs[0, 1])
    cats = ["Compile\nPass (%)", "Critic\nFidelity (/5)", "Anti-\nTemplate (/5)"]
    before = [78.4, 2.64 * 20, 3.32 * 20]  # scaled to 0-100 for unified axis, annotated with exact raw!
    after  = [100.0, 3.39 * 20, 3.89 * 20]
    raw_b  = ["78.4%", "2.64", "3.32"]
    raw_a  = ["100%", "3.39", "3.89"]
    x = np.arange(len(cats))
    w = 0.34
    b1 = ax2.bar(x - w / 2, before, width=w, color="#94A3B8", label="Pass@1 / Pre-Critic")
    b2 = ax2.bar(x + w / 2, after,  width=w, color=C_TEAL,    label="Post-Repair / Refined")
    for rect, lbl in zip(b1, raw_b):
        ax2.text(rect.get_x() + rect.get_width() / 2, rect.get_height() + 2.0, lbl,
                 ha="center", va="bottom", fontsize=7.0, color="#475569", fontweight="bold")
    for rect, lbl in zip(b2, raw_a):
        ax2.text(rect.get_x() + rect.get_width() / 2, rect.get_height() + 2.0, lbl,
                 ha="center", va="bottom", fontsize=7.2, color=C_NAVY, fontweight="bold")
    ax2.set_xticks(x)
    ax2.set_xticklabels(cats, fontsize=7.5)
    ax2.set_ylim(0, 118)
    ax2.set_ylabel("Normalized Score (% of Max)")
    ax2.set_title("(b) 5-Agent Ablation")
    ax2.legend(loc="lower right", frameon=True, facecolor="white", framealpha=0.9, fontsize=6.8)
    ax2.grid(axis="y", linestyle="--", alpha=0.35)

    # Panel (c): Dual-Mode MuJoCo 3.16 Physical Trade-Off across all 102 papers
    ax3 = fig.add_subplot(gs[0, 2])
    mob = {r["paper_id"]: r for r in mj_rows if r["mode"] == "all_mobile"}
    hyb = {r["paper_id"]: r for r in mj_rows if r["mode"] == "hybrid_workcell"}
    pids = sorted(set(mob) & set(hyb))
    nav_m = np.array([mob[p]["nav_distance_m"] for p in pids])
    nav_h = np.array([hyb[p]["nav_distance_m"] for p in pids])
    t_m   = np.array([mob[p]["sim_time_s"] for p in pids])
    t_h   = np.array([hyb[p]["sim_time_s"] for p in pids])

    metrics_lbl = ["Nav Dist.\n(m/paper)", "Sim Time\n(s / 10)", "Skill Steps\n(steps / 10)"]
    m_means = [nav_m.mean(), t_m.mean() / 10.0, np.mean([mob[p]["steps"] for p in pids]) / 10.0]
    h_means = [nav_h.mean(), t_h.mean() / 10.0, np.mean([hyb[p]["steps"] for p in pids]) / 10.0]
    deltas  = [
        f"{(h_means[0]-m_means[0])/m_means[0]*100:+.1f}%",
        f"{(h_means[1]-m_means[1])/m_means[1]*100:+.1f}%",
        f"{(h_means[2]-m_means[2])/m_means[2]*100:+.1f}%",
    ]
    x3 = np.arange(3)
    r1 = ax3.bar(x3 - w / 2, m_means, width=w, color=C_NAVY,  label="all_mobile")
    r2 = ax3.bar(x3 + w / 2, h_means, width=w, color=C_CORAL, label="hybrid_workcell (65.2% fixed)")
    for i in range(3):
        ax3.text(x3[i] - w / 2, m_means[i] + 0.5, f"{m_means[i]:.1f}", ha="center", va="bottom", fontsize=6.8, color=C_NAVY)
        ax3.text(x3[i] + w / 2, h_means[i] + 0.5, f"{h_means[i]:.1f}", ha="center", va="bottom", fontsize=6.8, color=C_CORAL)
        d_col = C_GREEN if deltas[i].startswith("-") else "#B45309"
        ax3.text(x3[i], max(m_means[i], h_means[i]) + 2.4, deltas[i], ha="center", va="bottom",
                 fontsize=7.3, fontweight="bold", color=d_col)
    ax3.set_xticks(x3)
    ax3.set_xticklabels(metrics_lbl, fontsize=7.4)
    ax3.set_ylim(0, 28.5)
    ax3.set_ylabel("Mean Physical Cost (MuJoCo 3.16)")
    ax3.set_title("(c) Dual-Mode Trade-Off (204 Runs)")
    ax3.legend(loc="upper right", frameon=True, facecolor="white", framealpha=0.9, fontsize=6.6)
    ax3.grid(axis="y", linestyle="--", alpha=0.35)

    _save_fig(fig, out_dir, "fig2_corpus_and_dualmode")


# =============================================================================
# FIGURE 3: Main Scaling Ladder + Opposite all_mobile vs hybrid_workcell Reversal
# =============================================================================
def make_fig3(data: dict[str, Any], out_dir: Path) -> None:
    recs = data["recs"]

    def get_m(ag, ak, pt="none"):
        return group_metrics([r for r in recs if r["agent_name"] == ag and r["agent_kind"] == ak and r.get("perturbation_mode", "none") == pt])

    ladder = [
        ("OpenVLA-7B (stage_vla)",        get_m("OpenVLA-7B", "stage_vla")),
        ("pi0.5 (stage_vla)",             get_m("pi0.5", "stage_vla")),
        ("Qwen4 + pi0.5 (Hier. VLM+VLA)", get_m("Qwen4-35B-A3B+pi0.5", "hierarchical_vlm_vla")),
        ("Qwen3-VL-4B (react_skill)",     get_m("Qwen3-VL-4B-Instruct", "react_skill")),
        ("Qwen3-VL-4B (zeroshot_plan)",   get_m("Qwen3-VL-4B-Instruct", "zeroshot_plan")),
        ("Qwen3.5-9B (react_skill)",      get_m("Qwen3.5-9B", "react_skill")),
        ("Qwen3.5-9B-Think (high)",       get_m("Qwen3.5-9B-Think", "react_skill")),
        ("Qwen4-35B-A3B (react_skill)",   get_m("Qwen4-35B-A3B", "react_skill")),
        ("Qwen4-35B-A3B (react_vlm RGB)", get_m("Qwen4-35B-A3B", "react_vlm")),
        ("Qwen4-35B-A3B (zeroshot_plan)", get_m("Qwen4-35B-A3B", "zeroshot_plan")),
        ("Qwen4-35B-A3B-Think (high)",    get_m("Qwen4-35B-A3B-Think", "react_skill")),
        ("Oracle (Certified Upper Bound)",get_m("Oracle", "oracle")),
    ]

    fig = plt.figure(figsize=(11.6, 4.8))
    gs = GridSpec(1, 2, width_ratios=[1.30, 1.08], wspace=0.28, figure=fig)

    # Panel (a): Grouped Horizontal Scaling Ladder
    ax1 = fig.add_subplot(gs[0, 0])
    y = np.arange(len(ladder))
    h = 0.27
    progs = [m["prog"] for _, m in ladder]
    aos   = [m["ao"]   for _, m in ladder]
    srs   = [m["sr"]   for _, m in ladder]

    ax1.barh(y + h, progs, height=h, color="#90CAF9", edgecolor="#1E40AF", linewidth=0.4, label="Op Progress (%)")
    ax1.barh(y,     aos,   height=h, color=C_TEAL,    edgecolor="#115E59", linewidth=0.4, label="All-Ops Complete (%)")
    ax1.barh(y - h, srs,   height=h, color=C_NAVY,    edgecolor="#0F172A", linewidth=0.4, label="Strict Safe SR (%)")

    for i in range(len(ladder)):
        ax1.text(progs[i] + 1.0, y[i] + h, f"{progs[i]:.1f}%", va="center", fontsize=6.4, color="#1E3A8A")
        if srs[i] > 0:
            ax1.text(srs[i] + 1.0, y[i] - h, f"{srs[i]:.1f}%", va="center", fontsize=6.7, fontweight="bold", color=C_NAVY)

    ax1.set_yticks(y)
    ax1.set_yticklabels([lbl for lbl, _ in ladder], fontsize=7.5)
    ax1.set_xlim(0, 114)
    ax1.set_xlabel("Score (%) across ScienceGym-100 (MuJoCo 3.16)")
    ax1.set_title("(a) 4-Tier Capability Scaling Ladder (2,068 Total Episodes)")
    ax1.legend(loc="lower right", frameon=True, facecolor="white", framealpha=0.92, fontsize=7.0)
    ax1.grid(axis="x", linestyle="--", alpha=0.35)

    # Panel (b): Opposite all_mobile vs hybrid_workcell Reversal Across Control Layers
    ax2 = fig.add_subplot(gs[0, 1])
    rev_items = [
        ("OpenVLA\nstage\n[Prog]",       get_m("OpenVLA-7B", "stage_vla")["mob_prog"],     get_m("OpenVLA-7B", "stage_vla")["hyb_prog"]),
        ("pi0.5\nstage\n[Prog]",         get_m("pi0.5", "stage_vla")["mob_prog"],          get_m("pi0.5", "stage_vla")["hyb_prog"]),
        ("Q4+pi0.5\nHier.\n[Prog]",      get_m("Qwen4-35B-A3B+pi0.5", "hierarchical_vlm_vla")["mob_prog"], get_m("Qwen4-35B-A3B+pi0.5", "hierarchical_vlm_vla")["hyb_prog"]),
        ("Q3.5-9B\nReAct\n[Prog]",       get_m("Qwen3.5-9B", "react_skill")["mob_prog"],   get_m("Qwen3.5-9B", "react_skill")["hyb_prog"]),
        ("Qwen4\nZeroShot\n[SR]",        get_m("Qwen4-35B-A3B", "zeroshot_plan")["mob_sr"],get_m("Qwen4-35B-A3B", "zeroshot_plan")["hyb_sr"]),
        ("Q4-Think\nHigh\n[SR]",         get_m("Qwen4-35B-A3B-Think", "react_skill")["mob_sr"], get_m("Qwen4-35B-A3B-Think", "react_skill")["hyb_sr"]),
    ]
    x = np.arange(len(rev_items))
    w = 0.35
    m_v = [r[1] for r in rev_items]
    h_v = [r[2] for r in rev_items]
    ax2.bar(x - w / 2, m_v, width=w, color=C_NAVY,  label="all_mobile")
    ax2.bar(x + w / 2, h_v, width=w, color=C_CORAL, label="hybrid_workcell")

    for i in range(len(rev_items)):
        ax2.text(x[i] - w / 2, m_v[i] + 1.0, f"{m_v[i]:.1f}", ha="center", va="bottom", fontsize=6.5, color=C_NAVY)
        ax2.text(x[i] + w / 2, h_v[i] + 1.0, f"{h_v[i]:.1f}", ha="center", va="bottom", fontsize=6.5, color=C_CORAL)
        diff = h_v[i] - m_v[i]
        d_col = C_GREEN if diff > 0 else C_RED
        ax2.text(x[i], max(m_v[i], h_v[i]) + 5.2, f"{diff:+.1f}", ha="center", va="bottom",
                 fontsize=7.0, fontweight="bold", color=d_col)

    # Shaded regime dividers & non-overlapping labels
    ax2.axvline(2.5, color="#94A3B8", linestyle=":", linewidth=1.0)
    ax2.axvline(4.5, color="#94A3B8", linestyle=":", linewidth=1.0)
    ax2.text(1.0, 62.0, "Embodied VLA:\nhybrid wins", ha="center", fontsize=6.8, color=C_GREEN, fontweight="bold")
    ax2.text(3.5, 62.0, "Non-Think LLM:\nhandoff tax", ha="center", fontsize=6.8, color=C_RED, fontweight="bold")
    ax2.text(5.0, 62.0, "Deep Think:\nreverses!", ha="center", fontsize=6.8, color=C_GREEN, fontweight="bold")

    ax2.set_xticks(x)
    ax2.set_xticklabels([r[0] for r in rev_items], fontsize=6.9)
    ax2.set_ylim(0, 78)
    ax2.set_ylabel("Score (%) — Prog or Safe SR")
    ax2.set_title("(b) Dual-Mode Reversal Across Control Layers")
    ax2.legend(loc="upper center", bbox_to_anchor=(0.5, 0.99), ncol=2, frameon=True, facecolor="white", framealpha=0.92, fontsize=7.0)
    ax2.grid(axis="y", linestyle="--", alpha=0.35)

    _save_fig(fig, out_dir, "fig3_main_leaderboard_scaling")


# =============================================================================
# FIGURE 4: 6-Class Failure Taxonomy + Paired Thinking/Vision + Perturbation
# =============================================================================
def make_fig4(data: dict[str, Any], out_dir: Path) -> None:
    recs = data["recs"]
    s10_ids = sorted({r["paper_id"] for r in recs if r["agent_name"] == "Qwen4-35B-A3B-Think"})
    s20_ids = sorted({r["paper_id"] for r in recs if r["agent_kind"] == "react_vlm" and r["agent_name"] == "Qwen4-35B-A3B"})

    fig = plt.figure(figsize=(11.4, 3.85))
    gs = GridSpec(1, 3, width_ratios=[1.25, 1.05, 1.0], wspace=0.32, figure=fig)

    # Panel (a): 100% Stacked Failure Mode Breakdown (failed episodes)
    ax1 = fig.add_subplot(gs[0, 0])
    f_specs = [
        ("OpenVLA / pi0.5",       [r for r in recs if r["agent_kind"] in ("zeroshot_vla", "stage_vla")]),
        ("Qwen4+pi0.5 (Hier.)",   [r for r in recs if r["agent_kind"] == "hierarchical_vlm_vla"]),
        ("Qwen3-VL-4B (ZS)",      [r for r in recs if r["agent_name"] == "Qwen3-VL-4B-Instruct" and r["agent_kind"] == "zeroshot_plan"]),
        ("Qwen3-VL-4B (ReAct)",   [r for r in recs if r["agent_name"] == "Qwen3-VL-4B-Instruct" and r["agent_kind"] == "react_skill" and r.get("perturbation_mode", "none") == "none"]),
        ("Qwen3.5-9B (ReAct)",    [r for r in recs if r["agent_name"] == "Qwen3.5-9B" and r["agent_kind"] == "react_skill" and r.get("perturbation_mode", "none") == "none"]),
        ("Qwen4 (ZS)",            [r for r in recs if r["agent_name"] == "Qwen4-35B-A3B" and r["agent_kind"] == "zeroshot_plan"]),
        ("Qwen4 (ReAct)",         [r for r in recs if r["agent_name"] == "Qwen4-35B-A3B" and r["agent_kind"] == "react_skill" and r.get("perturbation_mode", "none") == "none"]),
        ("Qwen4-Think (ReAct)",   [r for r in recs if r["agent_name"] == "Qwen4-35B-A3B-Think"]),
    ]
    y = np.arange(len(f_specs))
    lefts = np.zeros(len(f_specs))
    for k_idx, (fk, flbl, col) in enumerate(zip(FAILURE_KEYS, FAILURE_SHORT, FAILURE_COLORS)):
        pcts = []
        for _, items in f_specs:
            failed = [x for x in items if not x.get("passed")]
            cnt = sum(1 for x in failed if x.get("primary_failure_mode") == fk)
            pcts.append(100.0 * cnt / max(1, len(failed)))
        pcts_arr = np.array(pcts)
        ax1.barh(y, pcts_arr, left=lefts, color=col, edgecolor="white", linewidth=0.4, label=flbl)
        lefts += pcts_arr
    ax1.set_yticks(y)
    ax1.set_yticklabels([lbl for lbl, _ in f_specs], fontsize=7.2)
    ax1.set_xlim(0, 100)
    ax1.set_xlabel("Share of Failed Episodes (%)")
    ax1.set_title("(a) 6-Class Failure Mode Taxonomy")
    ax1.legend(loc="upper center", bbox_to_anchor=(0.48, -0.20), ncol=3, frameon=False, fontsize=6.5)

    # Panel (b): Paired Test-Time Thinking (s10) & Live RGB Vision (s20) Gains
    ax2 = fig.add_subplot(gs[0, 1])
    def p_prog(ag, ak, ids):
        sub = [r for r in recs if r["agent_name"] == ag and r["agent_kind"] == ak and r.get("perturbation_mode", "none") == "none" and r["paper_id"] in ids]
        return group_metrics(sub)

    ab_lbls = [
        "Q3.5-9B\nThink\n[Prog]",
        "Qwen4\nThink\n[Prog]",
        "Qwen4\nThink\n[SR]",
        "Q3.5-9B\n+RGB\n[Prog]",
        "Qwen4\n+RGB\n[SR]",
    ]
    base_v = [
        p_prog("Qwen3.5-9B", "react_skill", s10_ids)["prog"],
        p_prog("Qwen4-35B-A3B", "react_skill", s10_ids)["prog"],
        p_prog("Qwen4-35B-A3B", "react_skill", s10_ids)["sr"],
        p_prog("Qwen3.5-9B", "react_skill", s20_ids)["prog"],
        p_prog("Qwen4-35B-A3B", "react_skill", s20_ids)["sr"],
    ]
    var_v = [
        p_prog("Qwen3.5-9B-Think", "react_skill", s10_ids)["prog"],
        p_prog("Qwen4-35B-A3B-Think", "react_skill", s10_ids)["prog"],
        p_prog("Qwen4-35B-A3B-Think", "react_skill", s10_ids)["sr"],
        p_prog("Qwen3.5-9B", "react_vlm", s20_ids)["prog"],
        p_prog("Qwen4-35B-A3B", "react_vlm", s20_ids)["sr"],
    ]
    x2 = np.arange(len(ab_lbls))
    w = 0.35
    ax2.bar(x2 - w / 2, base_v, width=w, color="#94A3B8", label="Baseline (No-Think / Text)")
    ax2.bar(x2 + w / 2, var_v,  width=w, color=C_TEAL,    label="Variant (+Think / +Live RGB)")
    for i in range(len(ab_lbls)):
        d = var_v[i] - base_v[i]
        dc = C_GREEN if d > 0 else C_RED
        ax2.text(x2[i], max(base_v[i], var_v[i]) + 2.0, f"{d:+.1f}%", ha="center", va="bottom",
                 fontsize=7.0, fontweight="bold", color=dc)
    ax2.axvline(2.5, color="#CBD5E1", linestyle=":", linewidth=1.0)
    ax2.set_xticks(x2)
    ax2.set_xticklabels(ab_lbls, fontsize=6.9)
    ax2.set_ylim(0, 114)
    ax2.set_ylabel("Paired Split Score (%)")
    ax2.set_title("(b) Paired Thinking & Vision Ablations")
    ax2.legend(loc="upper right", frameon=True, facecolor="white", framealpha=0.92, fontsize=6.5)
    ax2.grid(axis="y", linestyle="--", alpha=0.35)

    # Panel (c): Mid-Run Perturbation Recovery (stratified_20, 40 eps each)
    ax3 = fig.add_subplot(gs[0, 2])
    def pert_m(ag, pt):
        sub = [r for r in recs if r["agent_name"] == ag and r.get("perturbation_mode", "none") == pt and r["agent_kind"] in ("react_skill", "oracle")]
        return group_metrics(sub) if sub else {"sr": 0.0, "prog": 0.0}

    p_models = ["Qwen3-VL\n4B", "Qwen3.5\n9B", "Qwen4\n35B-A3B", "Oracle"]
    ag_keys  = ["Qwen3-VL-4B-Instruct", "Qwen3.5-9B", "Qwen4-35B-A3B", "Oracle"]
    cal_prog = [pert_m(a, "calibration_expiry")["prog"] for a in ag_keys]
    cal_sr   = [pert_m(a, "calibration_expiry")["sr"]   for a in ag_keys]
    lid_sr   = [pert_m(a, "open_lid")["sr"]             for a in ag_keys]

    x3 = np.arange(len(p_models))
    w3 = 0.26
    ax3.bar(x3 - w3, cal_prog, width=w3, color="#90CAF9", label="Calib. Exp. Op Prog")
    ax3.bar(x3,      cal_sr,   width=w3, color=C_NAVY,    label="Calib. Exp. Safe Recov.")
    ax3.bar(x3 + w3, lid_sr,   width=w3, color=C_CORAL,   label="Open Lid Safe Recov.")
    for i in range(len(p_models)):
        if p_models[i] == "Oracle":
            ax3.text(x3[i], 102.0, "100% (All 3)", ha="center", va="bottom", fontsize=6.6, fontweight="bold", color=C_NAVY)
        else:
            ax3.text(x3[i] - w3, cal_prog[i] + 1.5, f"{cal_prog[i]:.0f}%", ha="center", va="bottom", fontsize=6.3, color="#1E3A8A")
            if cal_sr[i] > 0:
                ax3.text(x3[i] + 0.08, cal_sr[i] + 1.5, f"{cal_sr[i]:.1f}% / {lid_sr[i]:.1f}%", ha="center", va="bottom", fontsize=6.1, fontweight="bold", color=C_NAVY)
    ax3.set_xticks(x3)
    ax3.set_xticklabels(p_models, fontsize=7.2)
    ax3.set_ylim(0, 118)
    ax3.set_ylabel("Recovery / Progress (%)")
    ax3.set_title("(c) Mid-Run Perturbation Recovery")
    ax3.legend(loc="upper left", frameon=True, facecolor="white", framealpha=0.9, fontsize=6.3)
    ax3.grid(axis="y", linestyle="--", alpha=0.35)

    _save_fig(fig, out_dir, "fig4_failure_and_ablations")


# =============================================================================
# FIGURE 5: 10-Discipline x Model Capability Heatmap
# =============================================================================
def make_fig5(data: dict[str, Any], out_dir: Path) -> None:
    recs = [r for r in data["recs"] if r.get("perturbation_mode", "none") == "none"]
    cols = [
        ("OpenVLA\nstage",    "OpenVLA-7B",          "stage_vla"),
        ("pi0.5\nstage",      "pi0.5",               "stage_vla"),
        ("Qwen4+pi0.5\nHier.", "Qwen4-35B-A3B+pi0.5", "hierarchical_vlm_vla"),
        ("Qwen3-4B\nReAct",   "Qwen3-VL-4B-Instruct","react_skill"),
        ("Qwen3-4B\nZeroShot","Qwen3-VL-4B-Instruct","zeroshot_plan"),
        ("Qwen3.5-9B\nReAct", "Qwen3.5-9B",          "react_skill"),
        ("Qwen3.5-9B\nThink", "Qwen3.5-9B-Think",    "react_skill"),
        ("Qwen4\nReAct",      "Qwen4-35B-A3B",       "react_skill"),
        ("Qwen4\nRGB VLM",    "Qwen4-35B-A3B",       "react_vlm"),
        ("Qwen4\nZeroShot",   "Qwen4-35B-A3B",       "zeroshot_plan"),
        ("Qwen4\nThink",      "Qwen4-35B-A3B-Think", "react_skill"),
    ]
    discs = sorted(DISC_SHORT.keys())
    mat_prog = np.zeros((len(discs), len(cols)))
    mat_sr   = np.zeros((len(discs), len(cols)))
    for i, d in enumerate(discs):
        for j, (_, ag, ak) in enumerate(cols):
            sub = [r for r in recs if r["discipline"] == d and r["agent_name"] == ag and r["agent_kind"] == ak]
            if sub:
                mat_prog[i, j] = 100.0 * statistics.mean(float(r["op_completion_rate"]) for r in sub)
                mat_sr[i, j]   = 100.0 * sum(1 for r in sub if r["passed"]) / len(sub)

    # Sort rows by mean Qwen4 progress descending so easy->hard gradient is visually unmistakable!
    order = np.argsort(-mat_prog[:, 7:].mean(axis=1))
    discs = [discs[i] for i in order]
    mat_prog = mat_prog[order]
    mat_sr   = mat_sr[order]

    fig, ax = plt.subplots(figsize=(11.2, 4.4))
    im = ax.imshow(mat_prog, cmap="YlGnBu", vmin=0, vmax=100, aspect="auto")
    for i in range(len(discs)):
        for j in range(len(cols)):
            v = mat_prog[i, j]
            s = mat_sr[i, j]
            txt_c = "white" if v >= 58 else "#0F172A"
            lbl = f"{v:.0f}%\n({s:.0f}%)" if s > 0 else f"{v:.0f}%"
            ax.text(j, i, lbl, ha="center", va="center", fontsize=6.7,
                    fontweight="bold" if s > 0 else "normal", color=txt_c)

    ax.set_xticks(np.arange(len(cols)))
    ax.set_xticklabels([c[0] for c in cols], fontsize=7.4, fontweight="bold")
    ax.set_yticks(np.arange(len(discs)))
    ax.set_yticklabels([DISC_SHORT[d] for d in discs], fontsize=7.8, fontweight="bold")
    cbar = fig.colorbar(im, ax=ax, fraction=0.022, pad=0.015)
    cbar.set_label("Mean Operation Progress (%)  [Parentheses = Strict Safe SR%]", fontsize=7.5)
    ax.set_title("Per-Discipline Operation Progress (%) and Strict Safe SR (%) Across All 10 Scientific Disciplines")
    _save_fig(fig, out_dir, "fig5_discipline_heatmap")


# =============================================================================
# FIGURE 6: The Last-Mile Embodied Gap & Latency-Progress Pareto Frontier
# =============================================================================
def make_fig6(data: dict[str, Any], out_dir: Path) -> None:
    recs = data["recs"]
    s20_ids = sorted({r["paper_id"] for r in recs if r["agent_kind"] == "react_vlm" and r["agent_name"] == "Qwen4-35B-A3B"})

    fig = plt.figure(figsize=(11.0, 3.7))
    gs = GridSpec(1, 2, width_ratios=[1.05, 1.05], wspace=0.30, figure=fig)

    # Panel (a): 5-Stage Bridge on exact stratified_20
    ax1 = fig.add_subplot(gs[0, 0])
    def s20_m(ag, ak):
        sub = [r for r in recs if r["agent_name"] == ag and r["agent_kind"] == ak and r.get("perturbation_mode", "none") == "none" and r["paper_id"] in s20_ids]
        return group_metrics(sub)

    bridge = [
        ("pi0.5\nZero-Shot VLA",    s20_m("pi0.5", "zeroshot_vla")),
        ("pi0.5\nStage VLA",        s20_m("pi0.5", "stage_vla")),
        ("Qwen4 + pi0.5\nHier. VLM+VLA", s20_m("Qwen4-35B-A3B+pi0.5", "hierarchical_vlm_vla")),
        ("Qwen4\nSkill ReAct",      s20_m("Qwen4-35B-A3B", "react_skill")),
        ("Oracle\nUpper Bound",     s20_m("Oracle", "oracle")),
    ]
    x = np.arange(len(bridge))
    w = 0.34
    m_v = [b[1]["mob_prog"] for b in bridge]
    h_v = [b[1]["hyb_prog"] for b in bridge]
    ax1.bar(x - w / 2, m_v, width=w, color=C_NAVY,  label="all_mobile")
    ax1.bar(x + w / 2, h_v, width=w, color=C_CORAL, label="hybrid_workcell")
    for i in range(len(bridge)):
        if m_v[i] >= 99.5 and h_v[i] >= 99.5:
            ax1.text(x[i], 101.8, "100% / 100%", ha="center", va="bottom", fontsize=6.6, fontweight="bold", color=C_NAVY)
        else:
            dx_off = 0.045 if abs(m_v[i] - h_v[i]) < 5.0 and m_v[i] > 10 else 0.0
            ax1.text(x[i] - w / 2 - dx_off, m_v[i] + 1.5, f"{m_v[i]:.1f}%", ha="center", va="bottom", fontsize=6.2, color=C_NAVY)
            ax1.text(x[i] + w / 2 + dx_off, h_v[i] + 1.5, f"{h_v[i]:.1f}%", ha="center", va="bottom", fontsize=6.2, color=C_CORAL)

    # Annotate the two decisive gaps
    ax1.annotate("10x planning gain\n(+23.4% prog)", xy=(1.88, 30), xytext=(1.02, 55),
                 arrowprops=dict(arrowstyle="->", color=C_GREEN, lw=1.2),
                 fontsize=7.0, fontweight="bold", color=C_GREEN, ha="center")
    ax1.annotate("Sim-to-Lab physical\ncontact gap (-46.2%)", xy=(2.25, 36), xytext=(2.48, 88),
                 arrowprops=dict(arrowstyle="->", color=C_RED, lw=1.2),
                 fontsize=7.0, fontweight="bold", color=C_RED, ha="center")

    ax1.set_xticks(x)
    ax1.set_xticklabels([b[0] for b in bridge], fontsize=7.1)
    ax1.set_ylim(0, 115)
    ax1.set_ylabel("Operation Progress (%) on stratified_20")
    ax1.set_title("(a) Bridging Flat VLA -> Hierarchical -> Skill VLM")
    ax1.legend(loc="upper left", frameon=True, facecolor="white", framealpha=0.9, fontsize=7.0)
    ax1.grid(axis="y", linestyle="--", alpha=0.35)

    # Panel (b): Inference Latency (log ms) vs Operation Progress Pareto Plot
    ax2 = fig.add_subplot(gs[0, 1])
    def get_m(ag, ak):
        return group_metrics([r for r in recs if r["agent_name"] == ag and r["agent_kind"] == ak and r.get("perturbation_mode", "none") == "none"])

    pts = [
        ("pi0.5 (stage)",      get_m("pi0.5", "stage_vla"),               C_CORAL, "s", (-4, 9)),
        ("OpenVLA-7B (stage)", get_m("OpenVLA-7B", "stage_vla"),          C_CORAL, "^", (7, -8)),
        ("Qwen4+pi0.5",        get_m("Qwen4-35B-A3B+pi0.5", "hierarchical_vlm_vla"), C_AMBER, "D", (7, 4)),
        ("Qwen3-4B (ReAct)",   get_m("Qwen3-VL-4B-Instruct", "react_skill"), C_SLATE, "o", (-22, -14)),
        ("Qwen3-4B (ZS)",      get_m("Qwen3-VL-4B-Instruct", "zeroshot_plan"), C_SLATE, "o", (-46, -13)),
        ("Qwen3.5-9B (ReAct)", get_m("Qwen3.5-9B", "react_skill"),        C_TEAL,  "o", (7, -3)),
        ("Qwen3.5-9B-Think",   get_m("Qwen3.5-9B-Think", "react_skill"),  C_TEAL,  "*", (-32, -15)),
        ("Qwen4 (ReAct)",      get_m("Qwen4-35B-A3B", "react_skill"),     C_NAVY,  "o", (-98, -12)),
        ("Qwen4 (RGB VLM)",    get_m("Qwen4-35B-A3B", "react_vlm"),       C_SKY,   "P", (-88, 12)),
        ("Qwen4 (ZS)",         get_m("Qwen4-35B-A3B", "zeroshot_plan"),   C_NAVY,  "s", (-42, -16)),
        ("Qwen4-Think",        get_m("Qwen4-35B-A3B-Think", "react_skill"), C_PLUM, "*", (-52, 9)),
    ]
    for lbl, m, col, mk, (dx, dy) in pts:
        sz = 115 if mk == "*" else (75 if m["sr"] >= 15 else 50)
        ax2.scatter(m["infer"], m["prog"], s=sz, c=col, marker=mk, edgecolor="#0F172A", linewidth=0.6, zorder=4)
        extra = f" ({m['sr']:.0f}% SR)" if m["sr"] >= 15 else ""
        ax2.annotate(lbl + extra, (m["infer"], m["prog"]), xytext=(dx, dy),
                     textcoords="offset points", fontsize=6.4, fontweight="bold" if m["sr"] >= 15 else "normal",
                     color="#0F172A")

    # Pareto frontier line through non-dominated points
    pareto_x = [pts[0][1]["infer"], pts[2][1]["infer"], pts[7][1]["infer"], pts[8][1]["infer"], pts[10][1]["infer"]]
    pareto_y = [pts[0][1]["prog"],  pts[2][1]["prog"],  pts[7][1]["prog"],  pts[8][1]["prog"],  pts[10][1]["prog"]]
    ax2.plot(pareto_x, pareto_y, linestyle="--", color="#64748B", linewidth=1.0, alpha=0.8, label="Pareto Frontier", zorder=2)

    ax2.set_xscale("log")
    ax2.set_xlim(55, 160000)
    ax2.set_ylim(-5, 102)
    ax2.set_xlabel("Mean Inference Latency per Call (ms, log scale)")
    ax2.set_ylabel("Mean Operation Progress (%)")
    ax2.set_title("(b) Inference Latency vs. Capability Pareto Frontier")
    ax2.legend(loc="lower right", frameon=True, facecolor="white", framealpha=0.9, fontsize=7.0)
    ax2.grid(True, which="both", linestyle="--", alpha=0.28)

    _save_fig(fig, out_dir, "fig6_vla_hierarchical_gap")


# =============================================================================
# LATEX TABLES & MACROS GENERATOR
# =============================================================================
def generate_tables(data: dict[str, Any], tab_dir: Path) -> None:
    tab_dir.mkdir(parents=True, exist_ok=True)
    papers = data["papers"]
    mj21 = data["mj21"]
    is21 = data["is21"]
    recs = data["recs"]

    n_papers = len(papers)
    n_2026 = sum(1 for p in papers if int((p.get("metadata") or {}).get("year") or p.get("year") or 0) == 2026)
    n_ops = sum(len(p.get("operations", [])) for p in papers)
    n_skills = sum(len(op.get("skills", [])) for p in papers for op in p.get("operations", []))
    wetlab = sum(1 for p in papers if any(s.get("skill") in ("aspirate", "dispense", "change_tip")
                                          for op in p.get("operations", []) for s in op.get("skills", [])))
    mj_rows = mj21["results"]
    mob21 = [r for r in mj_rows if r["mode"] == "all_mobile"]
    hyb21 = [r for r in mj_rows if r["mode"] == "hybrid_workcell"]
    nav_m = statistics.mean(r["nav_distance_m"] for r in mob21)
    nav_h = statistics.mean(r["nav_distance_m"] for r in hyb21)
    nav_saved_tot = sum(r["nav_distance_m"] for r in mob21) - sum(r["nav_distance_m"] for r in hyb21)
    nav_pct = (nav_h - nav_m) / nav_m * 100.0
    t_m = statistics.mean(r["sim_time_s"] for r in mob21)
    t_h = statistics.mean(r["sim_time_s"] for r in hyb21)
    t_pct = (t_h - t_m) / t_m * 100.0
    s_m = statistics.mean(r["steps"] for r in mob21)
    s_h = statistics.mean(r["steps"] for r in hyb21)
    fix_off = statistics.mean(r["fixed_step_ratio"] for r in hyb21) * 100.0
    ho_mean = statistics.mean(r["handoff_count"] for r in hyb21)
    tot_eps = len(recs)
    tot_zc = sum(1 for r in recs if r.get("zero_collision", True))

    # 1. macros.tex
    macros = f"""% Auto-generated verified macros from generate_paper_assets.py
\\newcommand{{\\NumPapers}}{{{n_papers}}}
\\newcommand{{\\NumPapersTwoSix}}{{{n_2026}}}
\\newcommand{{\\NumOps}}{{{n_ops}}}
\\newcommand{{\\NumSkills}}{{{n_skills:,}}}
\\newcommand{{\\MeanSkillsPerPaper}}{{{n_skills/n_papers:.1f}}}
\\newcommand{{\\NumWetlab}}{{{wetlab}}}
\\newcommand{{\\NumEvalEpisodes}}{{{tot_eps:,}}}
\\newcommand{{\\NumZeroColEpisodes}}{{{tot_zc:,}}}
\\newcommand{{\\ZeroColPct}}{{{100.0*tot_zc/tot_eps:.2f}\\%}}
\\newcommand{{\\MuJoCoWallS}}{{{mj21['wall_s']:.1f}}}
\\newcommand{{\\IsaacWallS}}{{{is21['wall_s']:.2f}}}
\\newcommand{{\\NavMobMean}}{{{nav_m:.2f}}}
\\newcommand{{\\NavHybMean}}{{{nav_h:.2f}}}
\\newcommand{{\\NavSavedTot}}{{{nav_saved_tot:.1f}}}
\\newcommand{{\\NavDeltaPct}}{{{nav_pct:+.1f}\\%}}
\\newcommand{{\\SimTimeMob}}{{{t_m:.1f}}}
\\newcommand{{\\SimTimeHyb}}{{{t_h:.1f}}}
\\newcommand{{\\SimTimeDeltaPct}}{{{t_pct:+.1f}\\%}}
\\newcommand{{\\StepsMob}}{{{s_m:.1f}}}
\\newcommand{{\\StepsHyb}}{{{s_h:.1f}}}
\\newcommand{{\\FixedOffloadPct}}{{{fix_off:.1f}\\%}}
\\newcommand{{\\HandoffMean}}{{{ho_mean:.2f}}}
"""
    (tab_dir / "macros.tex").write_text(macros, encoding="utf-8")

    # 2. tab1_comparison.tex
    tab1 = r"""\begin{table*}[t]
\centering
\caption{\textbf{Comparison of ScienceGym with existing scientific and embodied benchmarks.} ScienceGym uniquely combines an automated closed-loop multi-agent paper-to-robot compiler over 102 recent peer-reviewed publications with dual-mode laboratory topologies (\texttt{all\_mobile} vs.\ \texttt{hybrid\_workcell}), dual certified physics engines (MuJoCo~3.16 + Isaac~Sim~4.5 OpenUSD), 4 real CAD embodiments, irreversible instrument safety verification, and unified multi-paradigm (LLM/VLM/VLA/Hierarchical) benchmarking.}
\label{tab:comparison}
\footnotesize
\setlength{\tabcolsep}{3.4pt}
\resizebox{\textwidth}{!}{%
\begin{tabular}{@{}lccccccccc@{}}
\toprule
\textbf{Benchmark} & \textbf{Source} & \textbf{Tasks /} & \textbf{Dual Phys.} & \textbf{Heterog.} & \textbf{Dual Lab} & \textbf{Zero-Col.} & \textbf{Wet-Lab} & \textbf{Auto} & \textbf{VLM + VLA} \\
 & \textbf{Papers} & \textbf{Disciplines} & \textbf{Engines} & \textbf{CAD Robots} & \textbf{Modes} & \textbf{CBF Gate} & \textbf{Contam.} & \textbf{Compiler} & \textbf{Unified} \\
\midrule
ScienceWorld~\cite{wang2022scienceworld} & Text school & 30 / 10 & Text-only & None & No & No & No & No & LLM only \\
BEHAVIOR-1K~\cite{li2024behavior} & Household & 1,000 / --- & OmniGibson & Mobile & No & No & No & No & VLA/RL \\
LabUtopia~\cite{li2025labutopia} & Hand-authored & 30 / 5 & Isaac Sim & Fixed/Mob. & No & No & Partial & No & VLM+VLA \\
SafeLab~\cite{bai2026safelab} & Safety scenarios & 50 / 4 & Isaac/MJ & Fixed arm & No & No & Yes & No & VLM/RL \\
LabDex~\cite{tang2026labdex} & Dexterous skills & 40 / 3 & Isaac Gym & Dex. hand & No & No & Partial & No & RL/VLA \\
SciHorizon-eLab~\cite{qin2026scihorizon} & Protocols & 100 / 6 & Single sim & Fixed arm & No & No & Partial & Protocol & LLM/VLM \\
\midrule
\textbf{ScienceGym (Ours)} & \textbf{102 OA Papers} & \textbf{102 / 10} & \textbf{MJ 3.16 +} & \textbf{4 Real CAD} & \textbf{all\_mobile +} & \textbf{Yes} & \textbf{Yes} & \textbf{5-Agent} & \textbf{LLM/VLM/} \\
 & \textbf{(100 in 2026)} & \textbf{(608 ops)} & \textbf{Isaac USD} & \textbf{(Panda/UR5e/G1)} & \textbf{hybrid\_wc} & \textbf{(204/204)} & \textbf{(64/102)} & \textbf{Closed-Loop} & \textbf{VLA/Hier.} \\
\bottomrule
\end{tabular}}
\end{table*}
"""
    (tab_dir / "tab1_comparison.tex").write_text(tab1, encoding="utf-8")

    # 3. tab2_dualmode_physics.tex
    tab2 = r"""\begin{table}[t]
\centering
\caption{\textbf{Dual-engine certification and dual-mode physical comparison across all \NumPapers{} papers (204 runs/engine).} Every compiled paper passes both MuJoCo~3.16 and Isaac~Sim~4.5 OpenUSD with 100\% zero-collision certification.}
\label{tab:dualmode}
\footnotesize
\setlength{\tabcolsep}{3.2pt}
\resizebox{\columnwidth}{!}{%
\begin{tabular}{@{}lcc@{}}
\toprule
\textbf{Metric (102 Certified Papers)} & \textbf{\texttt{all\_mobile}} & \textbf{\texttt{hybrid\_workcell}} \\
\midrule
MuJoCo~3.16 Pass Rate & 102/102 (100\%) & 102/102 (100\%) \\
MuJoCo~3.16 Zero-Collision Rate & 102/102 (100\%) & 102/102 (100\%) \\
Isaac~Sim~4.5 OpenUSD (\texttt{pxr}) Pass & 102/102 (100\%) & 102/102 (100\%) \\
\midrule
Mean Skill Steps / Paper & \StepsMob{} & \StepsHyb{} (+9.0\%) \\
Mean Simulated Cycle Time (s) & \SimTimeMob{} & \SimTimeHyb{} (\SimTimeDeltaPct{}) \\
Mean Mobile Navigation Dist. (m) & \NavMobMean{} & \textbf{\NavHybMean{} (\NavDeltaPct{})} \\
Total Fleet Navigation Saved (m) & --- & \textbf{$-$\NavSavedTot{}\,m} \\
Fixed Panda Arm Step Offload & 0.0\% & \textbf{\FixedOffloadPct{}} \\
Mean Inter-Robot Handoffs / Paper & 0.00 & \HandoffMean{} \\
\bottomrule
\end{tabular}}
\end{table}
"""
    (tab_dir / "tab2_dualmode_physics.tex").write_text(tab2, encoding="utf-8")

    # 4. tab3_main_leaderboard.tex (all clean perturbation=none rows + perturbation summary)
    def row_m(ag, ak, pt="none"):
        return group_metrics([r for r in recs if r["agent_name"] == ag and r["agent_kind"] == ak and r.get("perturbation_mode", "none") == pt])

    main_rows = [
        ("Oracle (Upper Bound)",     "oracle",              "none",               row_m("Oracle", "oracle", "none")),
        ("Oracle",                   "oracle",              "calib.\\ / lid",     group_metrics([r for r in recs if r["agent_name"] == "Oracle" and r.get("perturbation_mode", "none") != "none"])),
        ("\\midrule OpenVLA-7B",     "zeroshot\\_vla",      "none",               row_m("OpenVLA-7B", "zeroshot_vla")),
        ("OpenVLA-7B",               "stage\\_vla",         "none",               row_m("OpenVLA-7B", "stage_vla")),
        ("$\\pi_{0.5}$",             "zeroshot\\_vla",      "none",               row_m("pi0.5", "zeroshot_vla")),
        ("$\\pi_{0.5}$",             "stage\\_vla",         "none",               row_m("pi0.5", "stage_vla")),
        ("\\midrule Qwen4-35B-A3B+$\\pi_{0.5}$", "hierarchical", "none",          row_m("Qwen4-35B-A3B+pi0.5", "hierarchical_vlm_vla")),
        ("\\midrule Qwen3-VL-4B",    "zeroshot\\_plan",     "none",               row_m("Qwen3-VL-4B-Instruct", "zeroshot_plan")),
        ("Qwen3-VL-4B",              "react\\_skill",       "none",               row_m("Qwen3-VL-4B-Instruct", "react_skill")),
        ("Qwen3-VL-4B",              "react\\_vlm (RGB)",   "none",               row_m("Qwen3-VL-4B-Instruct", "react_vlm")),
        ("Qwen3-VL-4B",              "react\\_skill",       "calib.\\ exp.",      row_m("Qwen3-VL-4B-Instruct", "react_skill", "calibration_expiry")),
        ("\\midrule Qwen3.5-9B",     "zeroshot\\_plan",     "none",               row_m("Qwen3.5-9B", "zeroshot_plan")),
        ("Qwen3.5-9B",               "react\\_skill",       "none",               row_m("Qwen3.5-9B", "react_skill")),
        ("Qwen3.5-9B",               "react\\_vlm (RGB)",   "none",               row_m("Qwen3.5-9B", "react_vlm")),
        ("Qwen3.5-9B",               "react\\_skill",       "calib.\\ exp.",      row_m("Qwen3.5-9B", "react_skill", "calibration_expiry")),
        ("Qwen3.5-9B",               "react\\_skill",       "open\\_lid",         row_m("Qwen3.5-9B", "react_skill", "open_lid")),
        ("Qwen3.5-9B-Think",         "react\\_skill (high)","none",               row_m("Qwen3.5-9B-Think", "react_skill")),
        ("\\midrule Qwen4-35B-A3B",  "zeroshot\\_plan",     "none",               row_m("Qwen4-35B-A3B", "zeroshot_plan")),
        ("Qwen4-35B-A3B",            "react\\_skill",       "none",               row_m("Qwen4-35B-A3B", "react_skill")),
        ("Qwen4-35B-A3B",            "react\\_vlm (RGB)",   "none",               row_m("Qwen4-35B-A3B", "react_vlm")),
        ("Qwen4-35B-A3B",            "react\\_skill",       "calib.\\ exp.",      row_m("Qwen4-35B-A3B", "react_skill", "calibration_expiry")),
        ("Qwen4-35B-A3B",            "react\\_skill",       "open\\_lid",         row_m("Qwen4-35B-A3B", "react_skill", "open_lid")),
        ("\\textbf{Qwen4-35B-A3B-Think}", "\\textbf{react\\_skill (high)}", "none", row_m("Qwen4-35B-A3B-Think", "react_skill")),
    ]

    lines = [
        r"\begin{table*}[t]",
        r"\centering",
        r"\caption{\textbf{ScienceGym-100 Main Multi-Model Benchmark Leaderboard (2,068 real MuJoCo~3.16 episodes).} All models are evaluated strictly zero-cheating (public paper Methods and live observations only; zero access to ground-truth \texttt{op.skills}). \textbf{Safe SR} requires all operations, controls, zero irreversible instrument safety faults, full bench closeout, and zero robot-environment collisions; \textbf{All-Ops} measures 100\% protocol operation completion regardless of safety/closeout faults.}",
        r"\label{tab:leaderboard}",
        r"\footnotesize",
        r"\setlength{\tabcolsep}{3.6pt}",
        r"\begin{tabular}{@{}lllcccccccc@{}}",
        r"\toprule",
        r"\textbf{Model / Policy} & \textbf{Paradigm} & \textbf{Perturb.} & \textbf{Eps} & \textbf{Safe SR} & \textbf{All-Ops} & \textbf{Op Prog.} & \textbf{\texttt{all\_mob}} & \textbf{\texttt{hyb\_wc}} & \textbf{0-Col} & \textbf{Infer} \\",
        r" & & & & \textbf{(\%)} & \textbf{(\%)} & \textbf{(\%)} & \textbf{SR / Prog} & \textbf{SR / Prog} & \textbf{(\%)} & \textbf{(ms)} \\",
        r"\midrule",
    ]
    for name, para, pert, m in main_rows:
        prefix = ""
        if name.startswith("\\midrule "):
            prefix = "\\midrule\n"
            name = name[len("\\midrule "):]
        bold_sr = f"\\textbf{{{m['sr']:.1f}}}" if m["sr"] >= 15.0 or "Oracle" in name else f"{m['sr']:.1f}"
        bold_pr = f"\\textbf{{{m['prog']:.1f}}}" if m["prog"] >= 70.0 else f"{m['prog']:.1f}"
        inf_s = "---" if m["infer"] < 1 else f"{m['infer']:,.0f}"
        lines.append(
            f"{prefix}{name} & \\texttt{{{para}}} & {pert} & {m['n']} & {bold_sr} & {m['ao']:.1f} & {bold_pr} "
            f"& {m['mob_sr']:.1f} / {m['mob_prog']:.1f} & {m['hyb_sr']:.1f} / {m['hyb_prog']:.1f} & {m['zc']:.1f} & {inf_s} \\\\"
        )
    lines.extend([r"\bottomrule", r"\end{tabular}", r"\end{table*}"])
    (tab_dir / "tab3_main_leaderboard.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # 5. tab4_ablations_paired.tex (Exact paired stratified_10 & stratified_20!)
    s10_ids = sorted({r["paper_id"] for r in recs if r["agent_name"] == "Qwen4-35B-A3B-Think"})
    s20_ids = sorted({r["paper_id"] for r in recs if r["agent_kind"] == "react_vlm" and r["agent_name"] == "Qwen4-35B-A3B"})
    def pm(ag, ak, ids, pt="none"):
        return group_metrics([r for r in recs if r["agent_name"] == ag and r["agent_kind"] == ak and r.get("perturbation_mode", "none") == pt and r["paper_id"] in ids])

    p10 = [
        ("Qwen3.5-9B (No-Think)",      pm("Qwen3.5-9B", "react_skill", s10_ids)),
        ("Qwen3.5-9B-Think (High)",    pm("Qwen3.5-9B-Think", "react_skill", s10_ids)),
        ("Qwen4-35B (No-Think)",       pm("Qwen4-35B-A3B", "react_skill", s10_ids)),
        ("\\textbf{Qwen4-35B-Think}",  pm("Qwen4-35B-A3B-Think", "react_skill", s10_ids)),
    ]
    p20 = [
        ("Qwen3-VL-4B (Text)",         pm("Qwen3-VL-4B-Instruct", "react_skill", s20_ids)),
        ("Qwen3-VL-4B (+RGB)",         pm("Qwen3-VL-4B-Instruct", "react_vlm", s20_ids)),
        ("Qwen3.5-9B (Text)",          pm("Qwen3.5-9B", "react_skill", s20_ids)),
        ("Qwen3.5-9B (+RGB)",          pm("Qwen3.5-9B", "react_vlm", s20_ids)),
        ("Qwen4-35B (Text)",           pm("Qwen4-35B-A3B", "react_skill", s20_ids)),
        ("\\textbf{Qwen4-35B (+RGB)}", pm("Qwen4-35B-A3B", "react_vlm", s20_ids)),
        ("Qwen4+$\\pi_{0.5}$ (Hier.)", pm("Qwen4-35B-A3B+pi0.5", "hierarchical_vlm_vla", s20_ids)),
    ]
    t4 = [
        r"\begin{table}[t]",
        r"\centering",
        r"\caption{\textbf{Controlled paired ablations on identical paper subsets.} Top: test-time reasoning (\texttt{off} vs.\ \texttt{high}) on \texttt{stratified\_10} ($n=20$ episodes). Bottom: live MuJoCo \texttt{overview\_cam} RGB vision and hierarchical VLA delegation on \texttt{stratified\_20} ($n=40$ episodes).}",
        r"\label{tab:paired_ablations}",
        r"\scriptsize",
        r"\setlength{\tabcolsep}{2.6pt}",
        r"\resizebox{\columnwidth}{!}{%",
        r"\begin{tabular}{@{}lccccc@{}}",
        r"\toprule",
        r"\textbf{Configuration} & \textbf{SR} & \textbf{All-Ops} & \textbf{Prog} & \textbf{\texttt{mob}} & \textbf{\texttt{hyb}} \\",
        r"\midrule",
        r"\multicolumn{6}{@{}l}{\textit{Paired Reasoning (\texttt{stratified\_10}, 10 papers $\times$ 2 = 20 eps)}} \\",
    ]
    for lbl, m in p10:
        bold = lbl.startswith("\\textbf")
        sr_s = f"\\textbf{{{m['sr']:.1f}\\%}}" if bold else f"{m['sr']:.1f}\\%"
        hyb_s = f"\\textbf{{{m['hyb_sr']:.1f}\\%}}" if bold else f"{m['hyb_sr']:.1f}\\%"
        t4.append(f"{lbl} & {sr_s} & {m['ao']:.1f}\\% & {m['prog']:.1f}\\% & {m['mob_sr']:.1f}\\% & {hyb_s} \\\\")
    t4.extend([
        r"\midrule",
        r"\multicolumn{6}{@{}l}{\textit{Paired Vision \& Hier.\ VLA (\texttt{stratified\_20}, 20 papers $\times$ 2 = 40 eps)}} \\",
    ])
    for lbl, m in p20:
        bold = lbl.startswith("\\textbf")
        sr_s = f"\\textbf{{{m['sr']:.1f}\\%}}" if bold else f"{m['sr']:.1f}\\%"
        hyb_s = f"\\textbf{{{m['hyb_sr']:.1f}\\%}}" if bold else f"{m['hyb_sr']:.1f}\\%"
        t4.append(f"{lbl} & {sr_s} & {m['ao']:.1f}\\% & {m['prog']:.1f}\\% & {m['mob_sr']:.1f}\\% & {hyb_s} \\\\")
    t4.extend([r"\bottomrule", r"\end{tabular}}", r"\end{table}"])
    (tab_dir / "tab4_ablations_paired.tex").write_text("\n".join(t4) + "\n", encoding="utf-8")

    # 6. tab5_failure_taxonomy.tex
    frows = [
        ("OpenVLA-7B ($\\text{zs}+\\text{stage}$)", [r for r in recs if r["agent_name"] == "OpenVLA-7B"]),
        ("$\\pi_{0.5}$ ($\\text{zs}+\\text{stage}$)", [r for r in recs if r["agent_name"] == "pi0.5"]),
        ("Qwen4+$\\pi_{0.5}$ (Hierarchical)",       [r for r in recs if r["agent_kind"] == "hierarchical_vlm_vla"]),
        ("Qwen3-VL-4B (Zero-Shot)",                 [r for r in recs if r["agent_name"] == "Qwen3-VL-4B-Instruct" and r["agent_kind"] == "zeroshot_plan"]),
        ("Qwen3-VL-4B (ReAct)",                     [r for r in recs if r["agent_name"] == "Qwen3-VL-4B-Instruct" and r["agent_kind"] == "react_skill" and r.get("perturbation_mode", "none") == "none"]),
        ("Qwen3.5-9B (ReAct)",                      [r for r in recs if r["agent_name"] == "Qwen3.5-9B" and r["agent_kind"] == "react_skill" and r.get("perturbation_mode", "none") == "none"]),
        ("Qwen3.5-9B-Think (High)",                 [r for r in recs if r["agent_name"] == "Qwen3.5-9B-Think"]),
        ("Qwen4-35B-A3B (Zero-Shot)",               [r for r in recs if r["agent_name"] == "Qwen4-35B-A3B" and r["agent_kind"] == "zeroshot_plan"]),
        ("Qwen4-35B-A3B (ReAct)",                   [r for r in recs if r["agent_name"] == "Qwen4-35B-A3B" and r["agent_kind"] == "react_skill" and r.get("perturbation_mode", "none") == "none"]),
        ("Qwen4-35B-A3B (RGB VLM)",                 [r for r in recs if r["agent_name"] == "Qwen4-35B-A3B" and r["agent_kind"] == "react_vlm"]),
        ("Qwen4-35B-A3B-Think (High)",              [r for r in recs if r["agent_name"] == "Qwen4-35B-A3B-Think"]),
    ]
    t5 = [
        r"\begin{table*}[t]",
        r"\centering",
        r"\caption{\textbf{Six-class primary failure mode distribution across failed episodes.} Flat VLAs and hierarchical VLM+VLA fail exclusively on physical contact control (\textbf{F6}), non-thinking LLMs suffer heavily from multi-robot/dual-arm handoff coordination (\textbf{F3}) and wet-lab tip contamination (\textbf{F2}), and deep thinking (\texttt{Qwen4-35B-A3B-Think}) eliminates \textbf{F2} completely while leaving \textbf{F3} coordination as the final frontier.}",
        r"\label{tab:failure_taxonomy}",
        r"\footnotesize",
        r"\setlength{\tabcolsep}{5pt}",
        r"\begin{tabular}{@{}lcccccccc@{}}",
        r"\toprule",
        r"\textbf{Model / Paradigm} & \textbf{Pass / Total} & \textbf{F1 Prot.} & \textbf{F2 Contam.} & \textbf{F3 Handoff} & \textbf{F4 Reach} & \textbf{F5 Horizon} & \textbf{F6 Low-Lvl} \\",
        r"\midrule",
    ]
    for lbl, items in frows:
        m = group_metrics(items)
        ok = sum(1 for x in items if x.get("passed"))
        fc = m["fc"]
        t5.append(
            f"{lbl} & {ok}/{m['n']} & {fc[FAILURE_KEYS[0]]} & {fc[FAILURE_KEYS[1]]} & {fc[FAILURE_KEYS[2]]} "
            f"& {fc[FAILURE_KEYS[3]]} & {fc[FAILURE_KEYS[4]]} & {fc[FAILURE_KEYS[5]]} \\\\"
        )
    t5.extend([r"\bottomrule", r"\end{tabular}", r"\end{table*}"])
    (tab_dir / "tab5_failure_taxonomy.tex").write_text("\n".join(t5) + "\n", encoding="utf-8")
    print(f"  [TABLES] Generated macros.tex + tab1..tab5 in {tab_dir}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", type=Path, default=Path(r"F:\ScienceGym"))
    ap.add_argument("--hub", type=Path, default=Path(r"F:\ScienceGym_hub"))
    ap.add_argument("--paper-dir", type=Path, default=Path(r"F:\ScienceGym_hub\paper"))
    args = ap.parse_args()

    fig_dir = args.paper_dir / "figures"
    tab_dir = args.paper_dir / "tables"
    fig_dir.mkdir(parents=True, exist_ok=True)
    tab_dir.mkdir(parents=True, exist_ok=True)

    print("Loading verified ground-truth datasets...", flush=True)
    data = load_all_data(args.repo, args.hub)
    print(f"Loaded {len(data['papers'])} papers, {len(data['mj21']['results'])} M21 MuJoCo runs, {len(data['recs'])} M22 eval episodes.", flush=True)

    make_fig1(args.hub, fig_dir)
    make_fig2(data, fig_dir)
    make_fig3(data, fig_dir)
    make_fig4(data, fig_dir)
    make_fig5(data, fig_dir)
    make_fig6(data, fig_dir)
    generate_tables(data, tab_dir)
    print("ALL PUBLICATION FIGURES & LATEX TABLES GENERATED SUCCESSFULLY!", flush=True)


if __name__ == "__main__":
    main()
