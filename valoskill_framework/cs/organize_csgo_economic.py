"""
organize_csgo_economic.py - assemble Desktop/valorant_economy/csgo_economic/ with the Counter-Strike
datasets laid out and named like the VALORANT dataset (role_rounds, kills, rounds_scored,
player_report, player_assessment, report_by_*, players/ ...).

Files are hard-linked (same file, no extra disk space) and copied only if linking fails.
Re-run after any pipeline re-run; existing entries are replaced.
"""
import glob
import os
import shutil
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
FRAMEWORK = os.path.dirname(HERE)
DEST = os.path.join(os.path.dirname(FRAMEWORK), "csgo_economic")

# source folder -> (destination folder, {source file: destination name})
STANDARD = {"cs_rounds.csv": "role_rounds.csv", "cs_kills.csv": "kills.csv", "cs_assists.csv": "assists.csv",
            "cs_rounds_scored.csv": "rounds_scored.csv", "cs_kills_scored.csv": "kills_scored.csv",
            "cs_assists_scored.csv": "assists_scored.csv", "cs_kill_context.csv": "kill_context.csv",
            "cs_player_report.csv": "player_report.csv", "cs_player_assessment.csv": "player_assessment.csv",
            "cs_role_weights.csv": "role_weights.csv", "cs_roles.csv": "role_classification.csv",
            "cs_role_validation.csv": "role_validation.csv", "cs_report_by_side.csv": "report_by_side.csv",
            "cs_report_by_map.csv": "report_by_map.csv", "cs_report_by_context.csv": "report_by_context.csv",
            "csskill.log": "framework_output.log"}
HLTV = {"hltv_rounds.csv": "role_rounds.csv", "hltv_kills.csv": "kills.csv",
        "hltv_rounds_scored.csv": "rounds_scored.csv", "hltv_kills_scored.csv": "kills_scored.csv",
        "hltv_player_report.csv": "player_report.csv", "hltv_player_assessment.csv": "player_assessment.csv",
        "hltv_role_weights.csv": "role_weights.csv", "hltv_roles_awp_share.csv": "role_classification.csv",
        "hltv_player_map_stats.csv": "hltv_player_map_stats.csv",
        "hltv_pscore_vs_rating.csv": "pscore_vs_hltv_rating.csv",
        "hltv_report_by_side.csv": "report_by_side.csv", "hltv_report_by_map.csv": "report_by_map.csv",
        "hltv_report_by_context.csv": "report_by_context.csv", "hltv.log": "framework_output.log"}
PARTS = [
    ("output", "1_csgo_pro_2021-22_ESTA", STANDARD),
    ("output_cs2", "2_cs2_pro_demos_2026", STANDARD),
    ("output_hltv", "3_cs2_hltv_1988_maps_2026", HLTV),
    ("output_cs2_economy", "4_cs2_optimal_economy", None),
]
CODE = ["cs_extract.py", "csskill.py", "cs_kill_context.py", "cs2_to_esta.py", "cs_hltv_maps.py",
        "cs2_economy.py", "organize_csgo_economic.py", "README.md",
        "../valoskill.py", "../player_profile.py",
        "../cs_data/download_esta.py", "../cs_data/download_cs2.py", "../cs_data/download_hltv_demos.py"]


def place(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.exists(dst):
        os.remove(dst)
    try:
        os.link(src, dst)
        return "link"
    except OSError:
        shutil.copy2(src, dst)
        return "copy"


def main():
    os.makedirs(DEST, exist_ok=True)
    for src_dir, name, mapping in PARTS:
        src = os.path.join(HERE, src_dir)
        if not os.path.isdir(src):
            print(f"  skip {name}: {src_dir}/ not found")
            continue
        n = 0
        files = mapping.items() if mapping else [(os.path.basename(f), os.path.basename(f))
                                                   for f in glob.glob(os.path.join(src, "*.csv"))]
        for s, d in files:
            if os.path.exists(os.path.join(src, s)):
                place(os.path.join(src, s), os.path.join(DEST, name, d))
                n += 1
        players = os.path.join(src, "players")
        npl = 0
        if os.path.isdir(players):
            out = os.path.join(DEST, name, "players")
            shutil.rmtree(out, ignore_errors=True)
            for f in glob.glob(os.path.join(players, "**", "*.*"), recursive=True):
                place(f, os.path.join(out, os.path.relpath(f, players)))
                npl += 1
        print(f"  {name}: {n} files" + (f", players/ ({npl} files)" if npl else ""))
    os.makedirs(os.path.join(DEST, "code"), exist_ok=True)
    for f in CODE:
        p = os.path.normpath(os.path.join(HERE, f))
        if os.path.exists(p):
            shutil.copy2(p, os.path.join(DEST, "code", os.path.basename(p)))
    k = os.path.join(DEST, "5_kaggle_csgo_2015-2020")
    os.makedirs(k, exist_ok=True)
    if not glob.glob(os.path.join(k, "*.csv")):
        with open(os.path.join(k, "HOW_TO_ADD.txt"), "w", encoding="utf-8") as f:
            f.write("Download 'CS:GO Professional Matches' (mateusdmachado) from\n"
                    "https://www.kaggle.com/datasets/mateusdmachado/csgo-professional-matches\n"
                    "(free Kaggle account needed) and unzip results.csv, economy.csv, players.csv,\n"
                    "picks.csv into this folder. Then ask for it to be processed.\n")
    print(f"Done: {DEST}")


if __name__ == "__main__":
    main()
