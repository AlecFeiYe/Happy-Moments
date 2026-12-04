param(
    [string] $Python = "python",
    [string] $OutputDirectory = "dist"
)

$ErrorActionPreference = "Stop"
$project = Split-Path -Parent $PSScriptRoot
$outputPath = New-Item -ItemType Directory -Force $OutputDirectory
$buildPath = New-Item -ItemType Directory -Force (Join-Path $outputPath.FullName "build")

# Bundle only program assets. The journal database belongs to the user profile.
$arguments = @(
    "-m", "PyInstaller", "--noconfirm", "--onefile", "--windowed", "--name", "HappyMoments",
    "--distpath", $outputPath.FullName, "--workpath", $buildPath.FullName, "--specpath", $buildPath.FullName,
    "--icon", (Join-Path $project "static/app-sunrise-bright.ico"),
    "--add-data", ((Join-Path $project "templates/*.html") + ":templates"),
    "--add-data", ((Join-Path $project "static/*.css") + ":static"),
    "--add-data", ((Join-Path $project "static/*.ico") + ":static"),
    "--add-data", ((Join-Path $project "static/*.js") + ":static"),
    "--add-data", ((Join-Path $project "static/*.svg") + ":static"),
    (Join-Path $project "desktop.py")
)
& $Python @arguments
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }
