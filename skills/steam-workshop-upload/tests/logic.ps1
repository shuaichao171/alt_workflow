[CmdletBinding()]
param([Parameter(Mandatory = $true)][string]$Workspace)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$testRoot = Join-Path ([IO.Path]::GetFullPath($Workspace)) ('workshop-logic-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $testRoot -Force | Out-Null
$sourceGlob = [Security.SecurityElement]::Escape((Join-Path (Split-Path -Parent $PSScriptRoot) 'scripts/*.cs'))
$testSource = [Security.SecurityElement]::Escape((Join-Path $PSScriptRoot 'LogicTests.cs'))
$projectPath = Join-Path $testRoot 'WorkshopLogicTests.csproj'
@"
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType><TargetFramework>net10.0</TargetFramework>
    <AssemblyName>WorkshopLogicTests</AssemblyName><StartupObject>LogicTests</StartupObject>
    <ImplicitUsings>enable</ImplicitUsings><Nullable>disable</Nullable>
    <EnableDefaultCompileItems>false</EnableDefaultCompileItems><NuGetAudit>false</NuGetAudit>
  </PropertyGroup>
  <ItemGroup><Compile Include="$sourceGlob" /><Compile Include="$testSource" /></ItemGroup>
</Project>
"@ | Set-Content -LiteralPath $projectPath -Encoding utf8
$nugetConfig = Join-Path $testRoot 'NuGet.Config'
'<configuration><packageSources><clear /></packageSources></configuration>' | Set-Content -LiteralPath $nugetConfig -Encoding utf8
# 仅使用已安装的 SDK/本地包；包源为空，不下载或安装依赖。
& dotnet build $projectPath -c Release --configfile $nugetConfig -p:NuGetAudit=false
if ($LASTEXITCODE -ne 0) { throw '离线 AnyCPU 测试构建失败；未尝试联网恢复。' }
$executable = Join-Path $testRoot 'bin/Release/net10.0/WorkshopLogicTests.exe'
& $executable --logic-tests $testRoot
if ($LASTEXITCODE -ne 0) { throw '上传状态/标签逻辑回归失败。' }
& (Join-Path $PSScriptRoot 'offline.ps1') -Workspace $testRoot -ExecutablePath $executable
# offline.ps1 会对每次预期退出码自行断言并在失败时 throw；末次拒绝测试的 1 不是套件失败。
Write-Host "AnyCPU harness (native DLL calls disabled): $testRoot"
exit 0
