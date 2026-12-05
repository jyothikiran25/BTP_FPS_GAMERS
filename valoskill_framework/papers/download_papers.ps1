# Downloads the CS:GO / CS2 related-work papers into this folder.
# Run:  right-click -> "Run with PowerShell"   (or: powershell -ExecutionPolicy Bypass -File download_papers.ps1)
$ErrorActionPreference = "Continue"
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$papers = [ordered]@{
  "01_Xenopoulos2021_Optimal_Team_Economic_Decisions_CS.pdf"   = "https://arxiv.org/pdf/2109.12990"
  "02_Xenopoulos2020_Valuing_Player_Actions_CSGO_WPA.pdf"      = "https://arxiv.org/pdf/2011.01324"
  "03_Xenopoulos2022_ESTA_Dataset.pdf"                         = "https://arxiv.org/pdf/2209.09861"
  "04_Xu2024_Rating_CSGO_Players_PlusMinus.pdf"                = "https://arxiv.org/pdf/2409.05052"
  "05_BoberIrizar2024_Skill_Issues_CSGO_Rating_Systems.pdf"    = "https://arxiv.org/pdf/2410.02831"
  "06_Zhou2025_Valorant_Character_Roles_Clustering.pdf"        = "https://arxiv.org/pdf/2502.01250"
  "07_Rubin2022_Predicting_Round_Game_Winners_CSGO.pdf"        = "https://osf.io/download/61dfa6eac99ebd01b2016e5b/"
  "08_CS2_Player_Role_Classification_Lviv.pdf"                 = "https://publications.lnu.edu.ua/collections/index.php/electronics/article/download/5099/5611"
  "09_Otte2026_CS2_Playstyle_Role_Classification_Thesis.pdf"   = "https://theses.liacs.nl/pdf/2025-2026-OtteJJacob.pdf"
}
foreach ($name in $papers.Keys) {
  $out = Join-Path $dir $name
  if (Test-Path $out) { Write-Host "skip  $name (already here)"; continue }
  try {
    Invoke-WebRequest -Uri $papers[$name] -OutFile $out -UserAgent "Mozilla/5.0" -UseBasicParsing
    Write-Host ("ok    {0}  ({1:N0} KB)" -f $name, ((Get-Item $out).Length/1KB))
  } catch { Write-Host "FAIL  $name  -> open manually: $($papers[$name])" }
}
Write-Host "`nDone. Papers 10-12 in PAPERS.md need manual download (IEEE / Sloan / IPSJ)."
Read-Host "Press Enter to close"
