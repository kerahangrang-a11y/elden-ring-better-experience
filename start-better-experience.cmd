@echo off
setlocal

rem Better Experience launcher for me3 0.13.0.
rem No custom mod manager is required.
rem
rem Usage:
rem   start-better-experience.cmd [base-profile.me3] [me3.exe] [savefile]
rem
rem Defaults:
rem   base-profile = ..\me3\convergence - seamless.me3
rem   me3.exe      = ..\me3\Windows\me3.exe
rem   savefile     = not passed (use the base profile or game default)

set "HERE=%~dp0"
set "BASE_PROFILE=%HERE%..\me3\convergence - seamless.me3"
set "ME3_EXE=%HERE%..\me3\Windows\me3.exe"
set "SAVEFILE="

if not "%~1"=="" set "BASE_PROFILE=%~1"
if not "%~2"=="" set "ME3_EXE=%~2"
if not "%~3"=="" set "SAVEFILE=%~3"

if not exist "%ME3_EXE%" (
  echo [ERROR] me3.exe not found: "%ME3_EXE%"
  echo Usage: start-better-experience.cmd [base-profile.me3] [me3.exe] [savefile]
  exit /b 1
)

if not exist "%BASE_PROFILE%" (
  echo [ERROR] Base profile not found: "%BASE_PROFILE%"
  echo Usage: start-better-experience.cmd [base-profile.me3] [me3.exe] [savefile]
  exit /b 1
)

if not exist "%HERE%natives\BetterExperience.Core.dll" (
  echo [ERROR] Better Experience natives folder is incomplete.
  exit /b 1
)

if not exist "%HERE%natives\BetterExperience.AshEncounters.dll" (
  echo [ERROR] Better Experience natives folder is incomplete.
  exit /b 1
)

if not exist "%HERE%natives\BetterExperience.BossPriorityPlans.dll" (
  echo [ERROR] Better Experience natives folder is incomplete.
  exit /b 1
)

if not exist "%HERE%natives\BetterExperience.BossReinforcements.dll" (
  echo [ERROR] Better Experience natives folder is incomplete.
  exit /b 1
)

if not exist "%HERE%natives\BetterExperience.EnemyHealthBalance.dll" (
  echo [ERROR] Better Experience natives folder is incomplete.
  exit /b 1
)

if not exist "%HERE%natives\BetterExperience.SpiritAshes.dll" (
  echo [ERROR] Better Experience natives folder is incomplete.
  exit /b 1
)

if "%SAVEFILE%"=="" (
  "%ME3_EXE%" launch --profile "%BASE_PROFILE%" ^
    --native "%HERE%natives\BetterExperience.Core.dll" ^
    --native "%HERE%natives\BetterExperience.AshEncounters.dll" ^
    --native "%HERE%natives\BetterExperience.BossPriorityPlans.dll" ^
    --native "%HERE%natives\BetterExperience.BossReinforcements.dll" ^
    --native "%HERE%natives\BetterExperience.EnemyHealthBalance.dll" ^
    --native "%HERE%natives\BetterExperience.SpiritAshes.dll"
) else (
  "%ME3_EXE%" launch --profile "%BASE_PROFILE%" ^
    --native "%HERE%natives\BetterExperience.Core.dll" ^
    --native "%HERE%natives\BetterExperience.AshEncounters.dll" ^
    --native "%HERE%natives\BetterExperience.BossPriorityPlans.dll" ^
    --native "%HERE%natives\BetterExperience.BossReinforcements.dll" ^
    --native "%HERE%natives\BetterExperience.EnemyHealthBalance.dll" ^
    --native "%HERE%natives\BetterExperience.SpiritAshes.dll" ^
    --savefile "%SAVEFILE%"
)

endlocal
