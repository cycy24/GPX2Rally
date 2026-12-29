<# Construit des spéciales et les installe dans le jeu. L'application s'en sert ; on peut aussi le lancer à la main :
   tools\pwsh\pwsh.exe -File build.ps1 -Route routes\<nom> [-Installer]   une route
   tools\pwsh\pwsh.exe -File build.ps1 -Toutes                            tout refaire à neuf et réinstaller
   tools\pwsh\pwsh.exe -File build.ps1 -Retirer routes\<nom>              une route en moins dans le jeu
   tools\pwsh\pwsh.exe -File build.ps1 -Desinstaller                      plus rien de nous dans le jeu
   Après une mise à jour du jeu, les routes déjà installées sont refaites en même temps que la première installation. #>
param([string]$Route, [switch]$Installer, [switch]$Toutes, [string]$Retirer, [switch]$Desinstaller, [string]$Jeu)
$ErrorActionPreference = 'Stop'
trap { Write-Host "$_"; exit 1 }
$r = $PSScriptRoot; $export = "$r\export"; $python = "$r\tools\python\python.exe"
$env:PYTHONUTF8 = '1'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new()
$lieux = @(& $python "$r\src\gpx2rally\game.py" @(if ($Jeu) { $Jeu }))
if ($LASTEXITCODE -or $lieux.Count -ne 2) { throw 'ERREUR : Assetto Corsa Rally est introuvable. Indiquez son dossier dans l''onglet « Configuration ».' }
$Jeu, $travail = $lieux
if ($travail -ne "$r\work") {                  # logiciel et jeu sur deux disques : les outils vont avec le travail
    New-Item -ItemType Directory -Force $travail | Out-Null
    $marqueOutils = (Get-ChildItem "$r\work\bin" -Recurse -File | Measure-Object Length -Sum).Sum
    if (-not (Test-Path "$travail\bin\marque.txt") -or (Get-Content "$travail\bin\marque.txt" -Raw).Trim() -ne "$marqueOutils") {
        New-Item -ItemType Directory -Force "$travail\bin" | Out-Null
        Copy-Item "$r\work\bin\*" "$travail\bin" -Recurse -Force
        Set-Content "$travail\bin\marque.txt" $marqueOutils
    }
}
$fiches = "$travail\acr\specs-ir"; $dist = "$travail\acr\additive\dist"; $versions = "$travail\acr\versions.json"
$env:ACR_GAME_DIR = $Jeu; $env:ACRXS_WORK = $travail; $env:ACRXS_TOOLS_READY = '1'
$env:ACRXS_PREFIX = 'zz_g2r'; $env:ACRXS_CONTENT_ROOT = 'G2r'
$env:ACR_ADDITIVE = "$travail\bin\acr-additive\acr-additive.exe"
$env:DOTNET_ROOT = "$r\tools\dotnet"; $env:PATH = "$r\tools\pwsh;$r\tools\dotnet;$env:PATH"
function Etape([string]$nom, [scriptblock]$b) {
    Write-Host "== $nom"; $global:LASTEXITCODE = 0; & $b
    if ($LASTEXITCODE) { throw "$nom : échec ($LASTEXITCODE)" }
}
function JeuFerme { if (Get-Process acr -ErrorAction SilentlyContinue) { throw 'Fermez le jeu avant l''installation.' } }
function Chemin([string]$x) { if ([IO.Path]::IsPathRooted($x)) { $x } else { Join-Path $r $x } }
function Desinstaller { Etape 'Désinstallation' { pwsh -NoProfile -File "$export\scripts\install-ir-stages.ps1" -Prefix zz_g2r -Uninstall } }
function Installer { Etape 'Installation' { pwsh -NoProfile -File "$export\scripts\install-ir-stages.ps1" -Prefix zz_g2r } }
# les routes construites : dossier de la route -> fiche. Une route supprimée du disque n'en fait plus partie.
function Fiches {
    foreach ($f in Get-ChildItem $fiches -Filter *.json -ErrorAction SilentlyContinue) {
        $s = Get-Content $f.FullName -Raw | ConvertFrom-Json
        $d = Join-Path "$r\routes" (($s.IrDir -replace '\\ir\\?$', '' -split '\\')[-1])     # le logiciel a pu être déplacé
        if (Test-Path $s.IrDir) { $d = $s.IrDir -replace '\\ir\\?$', '' }
        [pscustomobject]@{ Fichier = $f.FullName; Id = $s.Id; Route = $d }
    }
}
function LireVersions { if (Test-Path $versions) { Get-Content $versions -Raw | ConvertFrom-Json -AsHashtable } else { @{} } }

$steamapps = Split-Path (Split-Path $Jeu)
$build = [regex]::Match((Get-Content "$steamapps\appmanifest_3917090.acf" -Raw), '"buildid"\s+"(\d+)"').Groups[1].Value
if (-not $build -and -not $Desinstaller) { throw 'ERREUR : version du jeu illisible. Lancez Steam une fois, puis recommencez.' }
$env:ACR_USMAP = "$travail\mappings\$build.usmap"

if ($Desinstaller) {
    JeuFerme; Desinstaller
    Get-ChildItem $fiches -Filter *.json -ErrorAction SilentlyContinue | Remove-Item     # sinon la prochaine installation les remettrait
    return
}
if ($Retirer) {
    JeuFerme
    if (-not (Test-Path $env:ACR_USMAP)) { throw 'ERREUR : le jeu a été mis à jour. Remettez d''abord les routes à jour, ou retirez-les toutes.' }
    $d = (Chemin $Retirer).TrimEnd('\')
    $f = @(Fiches | Where-Object { $_.Route -eq $d })
    if (-not $f) { throw 'ERREUR : cette route n''est pas dans le jeu.' }
    if (@(Get-ChildItem $fiches -Filter *.json).Count -le $f.Count) { Desinstaller; $f | ForEach-Object { Remove-Item $_.Fichier } }
    else {
        $f | ForEach-Object { Move-Item $_.Fichier "$($_.Fichier).retire" -Force }
        try { Installer } catch { $f | ForEach-Object { Move-Item "$($_.Fichier).retire" $_.Fichier -Force }; throw }
        $f | ForEach-Object { Remove-Item "$($_.Fichier).retire" }
    }
    $f | ForEach-Object { Get-ChildItem $dist -Filter "zz_g2r_s_$($_.Id.ToLowerInvariant())_P.*" -ErrorAction SilentlyContinue | Remove-Item }
    return
}
if (-not $Route -and -not $Toutes) { throw 'Indiquez -Route, -Toutes, -Retirer ou -Desinstaller.' }
if ($Installer -or $Toutes) { JeuFerme }
if ($Toutes -and -not (Get-ChildItem $fiches -Filter *.json -ErrorAction SilentlyContinue)) { throw 'ERREUR : aucune de vos routes n''est dans le jeu. Ouvrez une route, puis « Installer dans le jeu ».' }
$libre = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($travail)).AvailableFreeSpace / 1GB
if ($libre -lt 3) { throw ('ERREUR : il ne reste que {0:N1} Go sur le disque du jeu, il en faut 3' -f $libre) }

# --- le jeu : version, types, fichiers extraits (refaits quand la version change)
$marque = "$travail\acr\version-extraite.txt"
if ($Toutes -or -not (Test-Path $marque) -or (Get-Content $marque -Raw).Trim() -ne $build) {
    foreach ($d in 'legacy-vanilla', 'additive\legacy') { if (Test-Path "$travail\acr\$d") { Remove-Item "$travail\acr\$d" -Recurse -Force } }
}
if (-not (Test-Path $env:ACR_USMAP)) {
    try {
        Etape 'Lecture des types du jeu (le jeu s''ouvre puis se ferme)' {
            & "$travail\bin\bin\acr-mappings.exe" dump --game $Jeu --cache-dir "$travail\mappings" --allow-build-mismatch
        }
        Etape 'Contrôle des types du jeu' {
            . "$export\mods\common\vanilla.ps1"
            $vue = New-VanillaView $Jeu "$travail\acr\vanilla"
            & "$travail\bin\bin\acr-mappings.exe" validate --game $Jeu --cache-dir "$travail\mappings" --vanilla $vue
        }
    } catch {
        Remove-Item "$travail\mappings\$build.*" -ErrorAction SilentlyContinue      # sinon un fichier faux resservirait
        Write-Host $_
        throw "ERREUR : le jeu a été mis à jour (version $build) et ses fichiers ne se lisent plus. Voir « Après une mise à jour du jeu » dans HOWTO.md."
    }
}
Etape 'Extraction des modèles du jeu' { pwsh -NoProfile -File "$export\mods\stage\build.ps1" -ExtractOnly }
Set-Content $marque $build

# --- les routes
function Construire([string]$dossier) {
    $ir = $dossier
    if (Test-Path "$ir\projet.json") {
        Etape 'Relief et terrain' { & $python "$r\src\gpx2rally\terrain.py" $ir }
        $ir = "$ir\ir"
    }
    $s = Get-Content "$ir\stage.json" -Raw | ConvertFrom-Json
    $sol = if (Test-Path "$ir\render\land_cover\manifest.json") { 'land_cover=1' } else { 'on' }
    $fiche = "$fiches\$($s.id).json"
    if (Test-Path $fiche) { Copy-Item $fiche "$fiche.avant" -Force }
    function Fabriquer([string]$parc) {
        Etape 'Fiche de la spéciale' { pwsh -NoProfile -File "$export\scripts\gen-ir-spec.ps1" -Ir $ir -Id $s.id -LocationRow $s.location.id -ContentRoot G2r -ServicePark $parc -NativeGround $sol }
        Etape 'Construction' { pwsh -NoProfile -File "$export\mods\additive\build.ps1" -Stages $fiche -Prefix zz_g2r -Verify | ForEach-Object { $_; if ("$_" -match 'pad in the collision: .*cut up to ([\d.,]+) m, fill up to ([\d.,]+) m') { $script:terrasse = [Math]::Max([double]($Matches[1] -replace ',', '.'), [double]($Matches[2] -replace ',', '.')) } } }
    }
    $p = if (Test-Path "$dossier\projet.json") { Get-Content "$dossier\projet.json" -Raw | ConvertFrom-Json }
    $parc = if (-not $p -or $p.parc -eq 'aucun') { 'none' } else { 'AlsaceServicePark' }
    # le parc aplanit le terrain autour de lui : dans une pente, il défigurerait le vrai relief. Le refus est retenu pour ce tracé.
    $refus = "$dossier\sans-parc.txt"; $trace = (Get-FileHash "$ir\stage.json").Hash; $script:terrasse = 0.0
    if ($parc -ne 'none' -and (Test-Path $refus) -and (Get-Content $refus -Raw).Trim() -eq $trace) {
        Write-Host 'ATTENTION : terrain trop pentu près du départ : pas de parc d''assistance.'; $parc = 'none'
    }
    try {
        $sansParc = $null
        try {
            Fabriquer $parc
            if ($script:terrasse -gt 6) { $sansParc = "terrain trop pentu près du départ (il aurait fallu creuser ou remblayer $([Math]::Round($script:terrasse)) m) : pas de parc d'assistance." }
        } catch {
            if ($parc -eq 'none') { throw }
            Write-Host $_; $sansParc = 'le parc d''assistance ne trouve pas sa place près du départ : route construite sans lui.'
        }
        if ($sansParc) { Write-Host "ATTENTION : $sansParc"; Fabriquer 'none'; Set-Content $refus $trace }
    } catch {
        # une fiche sans spéciale empêcherait d'installer toutes les autres
        Remove-Item $fiche -ErrorAction SilentlyContinue
        if ((Test-Path "$fiche.avant") -and (Test-Path "$dist\zz_g2r_s_$($s.id.ToLowerInvariant())_P.utoc")) { Move-Item "$fiche.avant" $fiche -Force }
        throw
    } finally { Remove-Item "$fiche.avant" -ErrorAction SilentlyContinue }
    $v = LireVersions; $v[$s.id] = $build; $v | ConvertTo-Json | Set-Content $versions
}
$voulue = if ($Route) { (Chemin $Route).TrimEnd('\') }
if ($voulue) { Construire $voulue }
if (-not $Installer -and -not $Toutes) { return }

$v = LireVersions; $ratees = @()
foreach ($f in @(Fiches)) {
    if ($f.Route -eq ($voulue -replace '\\ir$', '') -or (-not $Toutes -and $v[$f.Id] -eq $build)) { continue }
    if (-not (Test-Path "$($f.Route)\projet.json") -and -not (Test-Path "$($f.Route)\stage.json")) {
        Write-Host "  $($f.Id) : sa route n'existe plus, retirée du jeu"; Remove-Item $f.Fichier; continue
    }
    Write-Host "-- $(Split-Path $f.Route -Leaf)"
    try { Construire $f.Route }
    catch {
        Write-Host $_; $ratees += Split-Path $f.Route -Leaf
        if ((LireVersions)[$f.Id] -ne $build) { Remove-Item $f.Fichier -ErrorAction SilentlyContinue }   # faite pour l'ancien jeu
    }
}
if (-not (Get-ChildItem $fiches -Filter *.json)) { throw 'ERREUR : aucune route n''a pu être construite, rien n''a été installé' }
Installer
if ($ratees) { Write-Host "ATTENTION : non reconstruites : $($ratees -join ', '). Ouvrez-les et installez-les une à une pour voir la cause." }
