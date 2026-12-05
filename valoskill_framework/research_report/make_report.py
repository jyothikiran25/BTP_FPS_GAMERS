"""Build the full research report PDF (Economic_Performance_Analysis_Report.pdf) from stats.json + charts."""
import json
import os

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.pdfmetrics import registerFontFamily
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

HERE = os.path.dirname(os.path.abspath(__file__))
S = json.load(open(os.path.join(HERE, "stats.json"), encoding="utf-8"))
OUT = os.path.join(HERE, "Economic_Performance_Analysis_Report.pdf")
for n, f in [("Arial", "arial"), ("Arial-Bold", "arialbd"), ("Arial-Italic", "ariali")]:
    pdfmetrics.registerFont(TTFont(n, rf"C:\Windows\Fonts\{f}.ttf"))
pdfmetrics.registerFont(TTFont("Consolas", r"C:\Windows\Fonts\consola.ttf"))
registerFontFamily("Arial", normal="Arial", bold="Arial-Bold", italic="Arial-Italic", boldItalic="Arial-Bold")

INK, MUTED, ACC, ACC2, RULE, TINT = (colors.HexColor(c) for c in
                                     ("#1d2433", "#5d6577", "#c63d50", "#2f6fb0", "#cfd4dd", "#eef2f8"))
ss = getSampleStyleSheet()
body = ParagraphStyle("b", parent=ss["Normal"], fontName="Arial", fontSize=9.6, leading=14, textColor=INK, spaceAfter=6)
small = ParagraphStyle("s", parent=body, fontSize=8.3, leading=11, spaceAfter=0)
smallb = ParagraphStyle("sb", parent=small, fontName="Arial-Bold")
h1 = ParagraphStyle("h1", parent=body, fontName="Arial-Bold", fontSize=15.5, leading=20, textColor=ACC2,
                    spaceBefore=8, spaceAfter=8, keepWithNext=1)
h2 = ParagraphStyle("h2", parent=body, fontName="Arial-Bold", fontSize=11.5, leading=15, spaceBefore=8, spaceAfter=4, keepWithNext=1)
cap = ParagraphStyle("c", parent=body, fontSize=8.3, leading=11, textColor=MUTED, spaceAfter=10)
code = ParagraphStyle("code", parent=small, fontName="Consolas", fontSize=8.2, leading=11.5,
                      backColor=colors.HexColor("#f3f4f7"), borderPadding=5, spaceBefore=3, spaceAfter=8)
title = ParagraphStyle("t", parent=body, fontName="Arial-Bold", fontSize=25, leading=31, alignment=TA_CENTER)
sub = ParagraphStyle("st", parent=body, fontSize=12, leading=17, alignment=TA_CENTER, textColor=MUTED)
story = []
P = lambda t, s=body: story.append(Paragraph(t, s))


def bullets(items):
    for t in items:
        P("• " + t)


def table(header, rows, widths):
    data = [[Paragraph(h, smallb) for h in header]] + [[Paragraph(str(c), small) for c in r] for r in rows]
    t = Table(data, colWidths=[w * mm for w in widths], repeatRows=1)
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BACKGROUND", (0, 0), (-1, 0), TINT),
                           ("LINEBELOW", (0, 0), (-1, 0), 0.8, ACC2), ("LINEBELOW", (0, 1), (-1, -1), 0.25, RULE),
                           ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                           ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    story.append(t)
    story.append(Spacer(1, 8))


def chart(name, width_mm, caption, heading=None):
    from PIL import Image as PI
    w, h = PI.open(os.path.join(HERE, "charts", name)).size
    story.append(KeepTogether(([Paragraph(heading, h2)] if heading else []) + [Image(os.path.join(HERE, "charts", name), width=width_mm * mm,
                                     height=width_mm * mm * h / w), Paragraph(caption, cap)]))


f = lambda n: f"{n:,}"
V = S["val_verdicts"]

# ------------------------------------------------------------ title
story += [Spacer(1, 50 * mm), Paragraph("Economic Performance Analysis", title),
          Paragraph("in Tactical Shooters", title), Spacer(1, 6),
          Paragraph("A role-aware framework for VALORANT, applied to CS:GO and CS2", sub), Spacer(1, 20 * mm),
          Paragraph("P Jyothikiran", sub), Paragraph("Electronics and Communication Engineering · Research project", sub),
          Paragraph("November 2026", sub), Spacer(1, 30 * mm),
          Paragraph(f"{f(S['val_matches'])} VALORANT matches · 1,558 CS:GO pro maps · 2,048 CS2 pro maps · "
                    f"{f(S['val_kills'] + 269980 + 286633)} kills analysed", sub), PageBreak()]

# ------------------------------------------------------------ abstract
P("Abstract", h1)
P("Kill counts and K/D ratios measure how much a player shoots, not how well they do their job. In tactical "
  "shooters such as VALORANT and Counter-Strike every player has a role (entry, support, anchor, AWPer …), spends "
  "a shared economy each round, and plays in very different situations (full buy against an eco, a match point, a "
  "1v3). This project builds <b>ValoSkill</b>, a role-aware framework that answers four questions for every player: "
  "(1) how well do they do their role's job, (2) how much do they help their team win, (3) how efficiently do they "
  "turn credits into impact, and (4) how do they perform relative to the situation.")
P("The framework is adapted from PandaSkill (De Bois et al., 2025) and Counter-Strike research (Xenopoulos et al., "
  "2020, 2021; HLTV Rating 3.0). It combines rule-based role tasks, one monotonic gradient-boosted model per role "
  "(PScore), a round win-probability model (Round Swing), an economic layer (E*, efficiency, cost per task), a "
  "context model (CAP) and an individual assessment with shrinkage and bootstrap confidence intervals.")
P(f"It was applied to {f(S['val_matches'])} ranked VALORANT matches ({f(S['val_rounds'])} player-rounds, "
  f"{f(S['val_players'])} players), and then extended to Counter-Strike: 1,558 professional CS:GO maps (ESTA), 60 "
  "CS2 pro demos, and 1,988 HLTV CS2 maps. Every role task raises the round win rate (VALORANT +19 to +57 "
  "points, CS:GO +27 to +52). The role models reach AUC 0.84–0.93. Rule-based CS roles match known professionals. "
  f"On the HLTV maps, PScore agrees with an HLTV-style rating at <b>r = {S['hltv_r_map']}</b> per player-map and "
  f"<b>r = {S['hltv_r_player']}</b> per player. A replication of the optimal-economy study on modern CS2 confirms "
  "the original findings.")

P("Contributions", h2)
bullets(["A role-aware performance score with interpretable parts (combat, role objective, team objective, support).",
         "An economic layer: the spending threshold E*, economic efficiency, cost per completed task and an efficiency "
         "matrix (perfect use / justified / saved / wasted / expected loss).",
         "Context-Adjusted Performance (CAP): performance against what the situation normally allows.",
         "An individual assessment that refuses to judge small samples (shrinkage, bootstrap CIs, minimum rounds).",
         "One method across two games, with behaviour-based roles for Counter-Strike and an external validation.",
         "A documented data-engineering pipeline that found and fixed 20+ real-data problems."])
story.append(PageBreak())

# ------------------------------------------------------------ data
P("1. Data", h1)
table(["Dataset", "Source and licence", "Size", "Used for"], [
    ["VALORANT ranked", "Riot match data via the unofficial HenrikDev API", f"{f(S['val_matches'])} matches, "
     f"{f(S['val_rounds'])} player-rounds, {f(S['val_players'])} players", "Main framework"],
    ["CS:GO pro (ESTA)", "Xenopoulos et al., parsed demos, CC-BY-SA 4.0", "1,558 maps, 41,074 rounds, 269,980 kills",
     "Full framework, kill context, roles"],
    ["CS2 pro demos", "cs2povarchive (Apache-2.0), parsed with demoparser2", "60 maps, 1,333 rounds",
     "Framework on current CS2, exact kill snapshots"],
    ["CS2 HLTV maps", "blanchon/cs2_dataset_demo metadata (scraped from HLTV, CC-BY-4.0)",
     "1,988 maps, 42,009 rounds, 286,633 kills", "Framework without positions, external validation"],
    ["CS2 round economy", "sneakyzero/cs2-pro-round-economy, CC-BY-4.0", "1,977 maps (quality-checked)",
     "Economy replication, money per player-round"],
], [32, 50, 48, 46])
P("<b>VALORANT sampling.</b> Riot only grants match data to approved production apps, so matches were collected "
  "through HenrikDev. Without a personal account, collection was seeded from the Asia-Pacific ranked leaderboard "
  "in four rank bands (Radiant, Immortal 3, 2, 1), then deepened to 40 ranked matches for the 148 players with the "
  "most data. Every match contributes all 10 players. The sample is high-skill (Immortal and Radiant, some Ascendant).")
P("<b>Constraints met during collection.</b> A network filter (Sophos) blocked valorant-api.com, so agent roles "
  "and map callouts came from the Internet Archive copy. HLTV.org itself was blocked and does not allow scraping, "
  "so HLTV data came from openly licensed HLTV-scraped datasets. Kaggle's CS:GO 2015–20 data needs a personal "
  "account and was left as a future addition.")

P("2. Pipeline", h1)
table(["Step", "Script", "What it does"], [
    ["Collect", "henrik_collect.py, download_*.py", "Leaderboard seeding, resumable downloads with retries"],
    ["Convert", "henrik_collect.py, cs2_to_esta.py", "HenrikDev → Riot match-v1 format; CS2 demos → ESTA format"],
    ["Extract", "valorant_role_metrics.py, cs_extract.py", "One row per player per round, one per kill, one per assist"],
    ["Score", "valoskill.py, csskill.py, cs_hltv_maps.py", "Role tasks, PScore, swing, economy, context, rating, assessment"],
    ["Context", "cs_kill_context.py", "~100 columns describing the moment of each CS kill"],
    ["Profile", "player_profile.py", "One folder per player with all their data and a summary"],
    ["Economy", "cs2_economy.py", "Game-win model and optimal buy (paper replication)"],
], [22, 60, 94])
story.append(PageBreak())

# ------------------------------------------------------------ method
P("3. Method", h1)
P("3.1 Roles", h2)
P("In VALORANT the role comes from the agent (Duelist, Initiator, Controller, Sentinel). Counter-Strike has no "
  "agents, so roles are assigned per player, per map and per side from behaviour, then cross-checked by k-means "
  "clustering:")
table(["Side", "Role", "Rule"], [
    ["Both", "AWPer", "Team's main AWP holder, AWP at freeze end in ≥ 40% of the map's rounds"],
    ["T", "Entry", "Most opening duels on the team, ≥ 25% of the team's openings"],
    ["T", "Lurker", "Largest mean distance to the nearest teammate, ≥ 1.25 × team median"],
    ["T", "Support", "Every other T player"],
    ["CT", "Anchor", "Within 700 units of a bombsite 15–35 s into the round in ≥ 50% of rounds"],
    ["CT", "Rotator", "Every other CT player"],
], [16, 22, 138])

P("3.2 Role tasks and Task Completion Score", h2)
P("Each role has two checks per side (1 = done). <b>TCS = (obj_1 + obj_2) / 2</b> gives 0, 0.5 or 1. A task is "
  "kept only if completing it raises the round win rate (section 4.1).")
table(["Role", "Attack / T", "Defense / CT"], [
    ["Duelist", "Won or traded the opening duel · team planted", "Kill before plant · no untraded first death"],
    ["Initiator", "Involved in the first kill · no untraded first death", "Same"],
    ["Controller", "Team planted · alive at plant or traded", "Alive mid-round or traded · kill or assist"],
    ["Sentinel", "Not first death · alive at plant or post-plant kill", "Zone held · zone or retake kill"],
    ["AWPer (CS)", "Opening pick or kill before plant · survived or traded", "Kill before plant · no untraded death before plant"],
    ["Entry (CS)", "Won or traded opening · team planted", "—"],
    ["Lurker (CS)", "Kill or assist · alive at plant or post-plant kill", "—"],
    ["Support (CS)", "Effective utility (flash assist, ≥ 2 flashed, ≥ 25 utility dmg) · traded / was traded / survived", "—"],
    ["Anchor / Rotator (CS)", "—", "Site held · site or retake kill / kill or assist · alive 40 s or traded"],
], [32, 72, 72])

P("3.3 PScore", h2)
P("For each role, an XGBoost classifier predicts whether the team wins the round from 15 player features in four "
  "groups: combat (kills, eco-adjusted kills, assists, deaths, damage, clutch kills), role objective (obj_1, obj_2), "
  "team objective (spike action, alive at plant, post-plant kills and utility) and team support (trades, utility "
  "assists, traded deaths). The model uses 300 trees, learning rate 0.05 and depth 3. Monotonic constraints let only "
  "deaths lower the prediction. Training is out-of-fold with 5 folds grouped by match, so no round is scored by a "
  "model that saw its own match. The predicted win probability is ranked against the training rounds of the same "
  "role (PandaSkill's percentile mapper):")
P("PScore = percentile of P_win among the role's training predictions (0–100, 50 = typical round)", code)
P("TreeSHAP contributions are summed per group to split every PScore into combat, role-objective, team-objective and "
  "support impact.")

P("3.4 Kill value: eco weight and Round Swing", h2)
P("<b>Eco-adjusted kills</b> (HLTV Rating 3.0 idea): each kill is weighted by how unlikely the killer's loadout class "
  "was to win that duel: eco_w = clip(2 × (1 − p_win(killer class vs victim class)), 0.25, 2). An even duel counts "
  "1.0, a rifle killing an eco about 0.67, an eco killing a rifle about 1.33.")
P("<b>Round Swing</b> (Xenopoulos et al., 2020): a gradient-boosted model predicts the attackers' round-win "
  "probability from players alive, team loadouts, spike and time. A kill's swing is the change in the killer team's "
  "win probability. Credit: killer 70% (100% if unassisted), assisters share 30%, victim −100%. States where a team "
  "is wiped out are never seen in training, so they are set directly (defenders wiped: attackers win; attackers wiped "
  "before the plant: defenders win; after the plant: the observed attacker win rate). Exit kills (win chance under 10% "
  "and the round lost) and important kills (≥ 15 points) are reported.")
story.append(PageBreak())

P("3.5 Economy", h2)
P("A segmented (hinge) regression per role fits PScore against money spent:")
P("P_expected = a + b1 × spend + b2 × max(0, spend − bp)", code)
P("The break point bp with the lowest squared error (33 candidates between the 10th and 90th percentile) is "
  "<b>E*</b>, the spend after which more money stops buying performance. <b>EE = PScore − P_expected</b> is "
  "output above what that spend usually buys; <b>TE</b> does the same for TCS. Cost per task = credits spent ÷ "
  "rounds with the task fully done, also relative to the role average. The efficiency matrix classifies each round "
  "as perfect use (spend below E*, task done), justified (above E*, done), saved (above E*, failed, weapon kept), "
  "wasted (above E*, failed, weapon lost) or expected loss (below E*, failed).")

P("3.6 Context-Adjusted Performance (CAP)", h2)
P("For each role a gradient-boosted regressor (150 trees, depth 3, out-of-fold by match) predicts PScore from "
  "information known at the start of the round only: own and enemy buy (eco / force / full / pistol), buy "
  "matchup, side, loadout gap, pressure round (overtime, match point or a close game), elimination round, loss "
  "streak and score.")
P("CAP = PScore − P_ctx_expected      CAP_task = TCS − TCS_ctx_expected", code)
P("Player summaries include CAP by buy matchup, in pressure vs normal rounds (pressure_delta) and after two or more "
  "lost rounds (resilience).")

P("3.7 Rating and individual assessment", h2)
P("An OpenSkill (Plackett-Luce) free-for-all rating ranks all 10 players by PScore each round; rating = μ − 3σ. "
  "The individual assessment, per player and role: ≥ 200 rounds = reliable, 100–199 = indicative, fewer = no verdict. "
  "Empirical-Bayes shrinkage pulls small samples toward the role mean:")
P("shrunk = μ + B × (mean − μ),   B = τ² / (τ² + σ² / n)", code)
P("A 95% bootstrap interval (500 resamples of whole matches) gives the verdict: above the role average if the "
  "interval is above it, below if it is below, otherwise around. Five dimensions (combat, role task, team play, "
  "economy, situation) are z-scored within the role; z ≥ +0.5 is a strength and z ≤ −0.5 a weakness.")

P("3.8 Awareness and kill context", h2)
P("At every kill, the positions and view directions of all living players give a <b>team blind spot</b> measure: "
  "was any of the victim's teammates facing the killer (within 30°)? Isolated deaths (nearest teammate over 15 m) and "
  "watch coverage are reported too. For Counter-Strike, a kill-context table adds about 100 columns per kill: both "
  "players' health, armour, weapon, ammo, movement, crouching, blindness, money and grenades; geometry (distance, "
  "height, crosshair error, facing); the fight (time to kill, who shot first, crossfire); team state; active smokes "
  "and molotovs; and, for CS2, the map callout of each player.")
story.append(PageBreak())

# ------------------------------------------------------------ results
P("4. Results", h1)
chart("task_validity.png", heading="4.1 Role tasks are valid in both games", width_mm=170, caption="Figure 1. Round win rate when the role task is done minus when it fails. All 15 "
      "role-and-side tasks have a large positive uplift. Initiator tasks are the weakest in VALORANT, likely because "
      "information gathered without a kill is not recorded.")
P("4.2 Model accuracy", h2)
table(["Model", "VALORANT", "CS:GO pro", "CS2 demos", "CS2 HLTV maps"], [
    ["PScore AUC (per role)", "0.872–0.898", "0.837–0.926", "0.845–0.904", "0.867–0.917"],
    ["Round win-probability AUC", "0.843", "0.867", "0.814", "0.864"],
    ["Side rule vs real plants", "57,440 / 57,440", "—", "—", "—"],
    ["View calibration (killer faces victim within 30°)", "100% of 700,572", "100% of 268,648", "100% of 8,662", "—"],
], [52, 31, 31, 31, 31])
P("Combat features carry most of the score (64–76% in VALORANT), but role objectives are a large share for "
  "Duelists (25%) and Controllers (28%), and team objectives for CS Lurkers and Supports (20–26%).")

chart("val_swing.png", heading="4.3 Kill value and awareness (VALORANT)", width_mm=150, caption="Figure 2. Average win chance a kill adds, by players alive before it. A kill in a 5v5 "
      f"adds {S['val_swing']['5v5']}%, a 1v1 kill {S['val_swing']['1v1']}%.")
P(f"Kills from an angle no enemy was watching made up {S['val_unwatched']}% of kills, and the killer's team then "
  f"won {S['val_unwatched_win']}% of rounds against {S['val_watched_win']}% when the angle was watched. "
  f"{S['val_isolated']}% of deaths were isolated (no teammate within 15 m). Sentinels are isolated most and "
  "Duelists are caught in blind spots least, which matches the roles.")

chart("val_loadout.png", heading="4.4 Economy", width_mm=150, caption="Figure 3. Mean PScore and team win rate by loadout value. Force buys (1–2k) "
      "perform worst, below full ecos.")
P("E* comes out low (VALORANT 600–3,050 credits, CS 650–1,100 $) because money spent ignores weapons carried over from "
  "the previous round: 9% of rounds have a full loadout bought earlier. Loadout value shows the expected pattern "
  "clearly, so computing E* on loadout value is the main recommended change.")
story.append(PageBreak())

P("4.5 Behaviour-based roles in Counter-Strike", h2)
rv = [r for r in S["csgo_roles"]]
table(["Role", "Side", "AWP share", "Opening rate", "Distance to teammate", "Time on a site", "Grenades / round"],
      [[r["role"], r["side"], r["awp_share"], "—" if str(r["opening_rate"]) == "nan" else r["opening_rate"],
        r["mean_mate_dist"], "—" if str(r["anchor_share"]) == "nan" else r["anchor_share"], r["utility_per_round"]]
       for r in rv], [22, 14, 22, 24, 34, 28, 30])
P("Each rule role has the profile its name implies. The cross-check against k-means clusters reaches 76% purity on CT "
  "and 66% on T, where roles overlap more in practice. Against known professionals: sh1ro (88%), m0NESY (86%) and "
  "broky (73%) are classed as AWPers; ropz as a Lurker (53% on T); Perfecto as an Anchor (93% on CT). Hybrid stars "
  "such as s1mple and ZywOo split about 50/50 between AWPer and rifler, as expected.")

chart("hltv_validation.png", heading="4.6 External validation", width_mm=115, caption=f"Figure 4. Mean PScore against mean HLTV-style rating for {S['hltv_players']} "
      f"players with ≥ 10 maps (r = {S['hltv_r_player']}); per player-map r = {S['hltv_r_map']} over 20,410 "
      "player-maps. The rating was computed by the dataset author from the demos in HLTV's style.")

chart("cs2_economy.png", heading="4.7 Optimal economy on CS2 (replication)", width_mm=170, caption="Figure 5. Replication of Xenopoulos, Coelho and Silva (2021) on 1,977 professional "
      "CS2 maps.")
table(["Finding", "Paper (CS:GO, 2021)", "This replication (CS2, 2026)"], [
    ["Eco round win rate", "3%", f"{S['cs2_buy_win']['Eco']}%"],
    ["Full buy round win rate", "59%", f"{S['cs2_buy_win']['Full Buy']}%"],
    ["Teams eco more than optimal", "Yes, about 3% map-win lost", "Yes, 3.5% lost per sub-optimal eco"],
    ["After a lost pistol round", "Half buy optimal", "Half buy optimal 86–89%; teams half buy 53% (T), 61% (CT)"],
    ["Lower OSE, more round wins", "r = −0.45", "r = −0.31 (95 teams)"],
], [48, 50, 78])

P("4.8 Individual verdicts (VALORANT)", h2)
P(f"Of {f(sum(V.values()))} player-role rows, {S['val_status'].get('reliable', 0)} are reliable and "
  f"{S['val_status'].get('indicative', 0)} indicative. Verdicts: {V.get('above role average', 0)} above, "
  f"{V.get('around role average', 0)} around and {V.get('below role average', 0)} below their role average; "
  f"{f(V.get('not enough data', 0))} have too few rounds and receive no verdict, strengths or weaknesses.")
story.append(PageBreak())

# ------------------------------------------------------------ engineering
P("5. Data engineering: problems found on real data", h1)
P("The framework was first built on synthetic data. Running it on real matches exposed these problems, all fixed:")
table(["Problem", "Effect", "Fix"], [
    ["Self-kills (own satchel, falls)", "Counted as kills and first kills", "Only enemy kills count"],
    ["Sage / Clove revives", "Wrong alive counts and clutches", "Revived players re-added"],
    ["Team-wipe states", "1v1 kills worth 5% instead of 45%", "Wipe states set directly"],
    ["Victim view not recorded (VALORANT)", "Aim duels impossible", "Reported as a limitation; CS used instead"],
    ["Ability kills unnamed", "6% of kills had no weapon", "Labelled 'Ability'"],
    ["ESTA time resets at the plant", "All post-plant logic wrong", "Times rebuilt from ticks"],
    ["ESTA match id = series id", "BO3 maps merged", "One id per map, series id kept"],
    ["17-digit SteamIDs as floats", "IDs corrupted, kills unmatched", "Stored as text 'S7656…'"],
    ["CS2 demos without flash events", "No utility data for 31 maps", "Rebuilt from detonations (97% precise)"],
    ["Flashes on observers / coaches", "Inflated enemies flashed", "Only the 10 players count"],
    ["CS2 bombsite is an entity id", "No A/B labels", "Plant spots clustered per map"],
    ["Network filter on valorant-api.com", "No roles or callouts", "Internet Archive copy, cached"],
    ["Leaderboard paging ignored", "Same players in every band", "Fetch a block and slice locally"],
    ["Unicode names, Excel encoding", "Crashes, unreadable names", "UTF-8 with BOM everywhere"],
    ["Small samples labelled", "Strengths from 18 rounds", "No labels below 100 rounds"],
], [52, 56, 68])

P("6. Limitations", h1)
bullets(["Observational models: PScore and CAP describe association with winning, not causation.",
         "VALORANT data has positions only at kill moments and no victim view, utility events or damage timestamps.",
         "Some role checks (team planted, alive at plant) overlap with winning and inflate their uplift.",
         "E* on money spent is too low; loadout value is recommended.",
         "High-skill samples only (Immortal–Radiant VALORANT, professional CS).",
         "CS2 radar 'spotted' flags are approximate, not exact line of sight; CS2 bombsite names may be swapped.",
         "Many VALORANT players have few matches, so most receive no verdict; deeper per-player collection helps.",
         "In-game leadership, communication and positioning between kills cannot be measured from match data."])

P("7. Future work", h1)
bullets(["Compute E*, EE and the efficiency matrix on loadout value.",
         "Add Kaggle CS:GO 2015–20 for a third era of the economy study and an official-rating comparison.",
         "Collect more CS2 demos per team so CS2 players reach the reliable sample size.",
         "Raise the important-kill threshold (about 56% of kills currently qualify).",
         "Use CS kill context (crosshair error, who shot first, crossfire) as context for duel-level ratings."])

P("8. Reproducibility", h1)
P("All code is in <font face='Consolas'>valoskill_framework/</font> and <font face='Consolas'>csgo_economic/code/</font>. "
  "Every dataset folder uses the same files: role_rounds, rounds_scored, kills_scored, assists_scored, player_report, "
  "player_assessment, report_by_side / map / context, role_weights, and players/&lt;name&gt;_&lt;id&gt;/.")
P("python henrik_collect.py --leaderboard 12 --region ap --matches 10<br/>"
  "python valorant_role_metrics.py data/riot<br/>python valoskill.py role_rounds.csv kills.csv<br/>"
  "python player_profile.py --all<br/>python cs/cs_extract.py cs_data/esta --out cs/output<br/>"
  "python cs/csskill.py cs/output<br/>python cs/cs_kill_context.py cs_data/esta cs/output<br/>"
  "python cs/cs_hltv_maps.py cs/output_hltv<br/>python cs/cs2_economy.py", code)

P("References", h1)
for t in ["De Bois et al. (2025). PandaSkill – Player Performance and Skill Rating in Esports. arXiv:2501.10049.",
          "Xenopoulos, Doraiswamy, Silva (2020). Valuing Player Actions in Counter-Strike: Global Offensive. IEEE Big Data.",
          "Xenopoulos, Coelho, Silva (2021). Optimal Team Economic Decisions in Counter-Strike. arXiv:2109.12990.",
          "Xenopoulos et al. (2022). ESTA: An Esports Trajectory and Action Dataset. github.com/pnxenopoulos/esta.",
          "HLTV.org. Rating 3.0 (eco-adjusted kills, round swing).",
          "Chen and Guestrin (2016). XGBoost: A Scalable Tree Boosting System. KDD.",
          "Weng and Lin (2011). A Bayesian Approximation Method for Online Ranking (OpenSkill / Plackett-Luce). JMLR.",
          "HenrikDev API (api.henrikdev.xyz); valorant-api.com; demoparser2; blanchon/cs2_dataset_demo; "
          "sneakyzero/cs2-pro-round-economy."]:
    P(t, small)
    story.append(Spacer(1, 3))


def footer(c, d):
    c.saveState()
    c.setFont("Arial", 7.5)
    c.setFillColor(MUTED)
    if d.page > 1:
        c.drawString(18 * mm, 10 * mm, "Economic Performance Analysis in Tactical Shooters · P Jyothikiran")
        c.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Page {d.page}")
    c.restoreState()


SimpleDocTemplate(OUT, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                  title="Economic Performance Analysis in Tactical Shooters", author="P Jyothikiran").build(
    story, onFirstPage=footer, onLaterPages=footer)
print("wrote", OUT)
