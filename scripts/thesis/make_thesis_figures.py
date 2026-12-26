"""生成开题报告用的评测结果图。"""

import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, "docs", "thesis", "figures")
os.makedirs(OUT, exist_ok=True)

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei"]
plt.rcParams["axes.unicode_minus"] = False

configs = ["dense+filter", "hybrid+filter", "adaptive"]
top1 = [0.700, 0.682, 0.655]
recall = [0.950, 0.932, 0.927]
mrr = [0.836, 0.824, 0.804]

x = np.arange(3)
width = 0.24
colors = ["#2E6B8A", "#4C9A6A", "#D98E3A"]

fig, ax = plt.subplots(figsize=(9.2, 4.6), dpi=220)
b1 = ax.bar(x - width, top1, width, label="Top-1", color=colors[0])
b2 = ax.bar(x, recall, width, label="Recall@5", color=colors[1])
b3 = ax.bar(x + width, mrr, width, label="MRR", color=colors[2])

for bars in (b1, b2, b3):
    for b in bars:
        ax.annotate(f"{b.get_height():.3f}",
                    xy=(b.get_x() + b.get_width() / 2, b.get_height()),
                    xytext=(0, 3), textcoords="offset points",
                    ha="center", va="bottom", fontsize=8)

ax.set_xticks(x)
ax.set_xticklabels(configs, fontsize=10)
ax.set_ylim(0.55, 1.0)
ax.set_ylabel("指标值", fontsize=10)
ax.set_title("P1 公平对照（120 题，统一实体过滤）", fontsize=12, pad=10)
ax.grid(axis="y", linestyle="--", alpha=0.35)
ax.legend(ncol=3, loc="upper center", bbox_to_anchor=(0.5, -0.12),
          frameon=False, fontsize=9)
ax.text(0.99, 0.02, "数据来源：results/retrieval/检索对比表.md",
        transform=ax.transAxes, ha="right", va="bottom",
        fontsize=7.5, color="#666666")

fig.tight_layout()
path = os.path.join(OUT, "p1_comparison.png")
fig.savefig(path, bbox_inches="tight", facecolor="white")
print("saved", path)
